"""Measure architecture, import evidence and AST complexity between Git trees."""

from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
from hashlib import sha256
from importlib.util import resolve_name
from io import BytesIO
import json
from pathlib import Path
import tarfile

from au_ree_v3.migration.audit import DUPLICATE_MIN_NODES, branch_score, function_body_fingerprint
from census_stage3_engineering import dependency_cycles
from engineering_benchmark import git, module_name, static_imports

ANALYZED_ROOTS = ('src', 'tools', 'config/research_profiles', 'tests', 'docs')
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
MODULE_IMPORTS = {'__import__', 'builtins.__import__', 'importlib.import_module'}
LITERAL_GETATTR = {'getattr', 'builtins.getattr'}


def source_files(repository, ref, paths):
    payload = git(repository, 'archive', '--format=tar', ref, *paths)
    with tarfile.open(fileobj=BytesIO(payload)) as archive:
        return {entry.name: archive.extractfile(entry).read() for entry in archive if entry.isfile()}


def private_name(name):
    return name.startswith('_') and not name.startswith('__')


def private_module(name):
    return bool(name) and any(private_name(part) for part in name.split('.'))


def qname(expression):
    if isinstance(expression, ast.Name):
        return (expression.id,)
    if isinstance(expression, ast.Attribute) and (prefix := qname(expression.value)):
        return (*prefix, expression.attr)
    return ()


def literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


class ImportEvidence:
    """Resolve static aliases within their lexical scopes and retain source locations."""

    def __init__(self, module, path, tree, modules):
        self.module = module
        self.path = path
        self.tree = tree
        self.package = module if path.endswith('/__init__.py') else module.rpartition('.')[0]
        self.modules = modules
        self.nodes = list(ast.walk(tree))
        self.parents = {child: parent for parent in self.nodes for child in ast.iter_child_nodes(parent)}
        self.aliases = defaultdict(dict)
        self.parameters = {scope: {argument.arg for argument in ast.iter_child_nodes(scope.args)
                                  if isinstance(argument, ast.arg)}
                           for scope in self.nodes if isinstance(scope, (*FUNCTIONS, ast.Lambda))}
        self.exports = {}
        self.edges = []
        self.private = []
        self.dynamic = []
        self._collect_imports()

    def ancestors(self, node):
        while node in self.parents:
            node = self.parents[node]
            yield node

    def scope(self, node):
        return next((item for item in self.ancestors(node) if isinstance(item, SCOPES)), self.tree)

    def add_site(self, sites, target, node, symbol, kind):
        if target not in self.modules or target == self.module:
            return
        ancestry = tuple(self.ancestors(node))
        type_guard = any(isinstance(item, ast.If) and qname(item.test)[-1:] == ('TYPE_CHECKING',)
                         for item in ancestry)
        scope = 'function' if any(isinstance(item, (*FUNCTIONS, ast.Lambda)) for item in ancestry) else 'module/class'
        sites.append({'origin': self.module, 'target': target, 'path': self.path, 'line': node.lineno,
                      'symbol': symbol, 'kind': kind, 'scope': scope, 'type_checking_guard': type_guard})

    def _collect_imports(self):
        for node in self.nodes:
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            local = self.aliases[self.scope(node)]
            for alias in node.names:
                name, spelling = alias.name, alias.name
                if alias.asname:
                    spelling += f' as {alias.asname}'
                if isinstance(node, ast.Import):
                    local[alias.asname or name.split('.')[0]] = name if alias.asname else name.split('.')[0]
                    self.add_site(self.edges, name, node, spelling, 'IMPORT')
                    if private_module(name):
                        self.add_site(self.private, name, node, spelling, 'PRIVATE_MODULE_IMPORT')
                    continue
                base = node.module or ''
                if node.level:
                    base = resolve_name('.' * node.level + base, self.package)
                binding = f'{base}.{name}'
                self.add_site(self.edges, base, node, spelling, 'FROM_IMPORT')
                self.add_site(self.edges, binding, node, spelling, 'FROM_SUBMODULE')
                if name == '*':
                    continue
                local[alias.asname or name] = binding
                if private_module(base):
                    self.add_site(self.private, base, node, spelling, 'PRIVATE_MODULE_IMPORT')
                elif private_name(name):
                    self.add_site(self.private, binding if binding in self.modules else base, node, spelling, 'FROM_IMPORT')

    def address(self, node):
        if isinstance(node, ast.Call):
            return self.import_address(node)
        parts = qname(node)
        if not parts:
            return None
        first, *rest = parts
        local_scopes = (item for item in self.ancestors(node) if isinstance(item, SCOPES))
        for local in (*local_scopes, self.tree):
            aliases = self.aliases.get(local, {})
            if first in aliases:
                return '.'.join((aliases[first], *rest))
            if first in self.parameters.get(local, ()):
                return None
        if first in {'getattr', '__import__'}:
            return '.'.join(parts)
        return None

    def import_address(self, node):
        function = self.address(node.func)
        if function not in MODULE_IMPORTS:
            return None
        argument = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == 'name'), None)
        name = literal(argument)
        if not name:
            return None
        if name.startswith('.'):
            package = node.args[1] if len(node.args) > 1 else next(
                (kw.value for kw in node.keywords if kw.arg == 'package'), None)
            package = self.package if qname(package) == ('__package__',) else literal(package)
            return resolve_name(name, package) if package else None
        return name

    def collect_assignments(self):
        """Track aliases created by direct assignment and literal import calls."""
        for node in sorted(self.nodes, key=lambda item: getattr(item, 'lineno', -1)):
            if isinstance(node, ast.Assign):
                destinations = node.targets
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                destinations = (node.target,)
            else:
                continue
            target = self.address(node.value)
            if target:
                for dest in destinations:
                    if isinstance(dest, ast.Name):
                        self.aliases[self.scope(node)][dest.id] = target
        self.exports = self.aliases[self.tree]

    def collect_accesses(self, resolve_export):
        for node in self.nodes:
            if isinstance(node, ast.Attribute) and private_name(node.attr):
                target = resolve_export(self.address(node.value))
                self.add_site(self.private, target, node, node.attr, 'MODULE_ATTRIBUTE')
            elif isinstance(node, ast.Call):
                function = self.address(node.func)
                if function in MODULE_IMPORTS:
                    target = self.import_address(node)
                    self.add_site(self.edges, target, node, target, 'LITERAL_MODULE_IMPORT')
                    if private_module(target):
                        self.add_site(self.private, target, node, target, 'PRIVATE_MODULE_IMPORT')
                    self.dynamic.append({'line': node.lineno, 'path': self.path, 'function': function,
                                         'resolved_target': target})
                if function in LITERAL_GETATTR and len(node.args) >= 2:
                    name = literal(node.args[1])
                    if name and private_name(name):
                        target = resolve_export(self.address(node.args[0]))
                        self.add_site(self.private, target, node, name, 'LITERAL_GETATTR')


def export_resolver(evidence):
    def resolve(address):
        seen = set()
        while address and address not in evidence and address not in seen:
            seen.add(address)
            base, _, name = address.rpartition('.')
            source = evidence.get(base)
            if not source:
                return None
            address = source.exports.get(name)
        return address if address in evidence else None
    return resolve


def ast_metrics(trees):
    functions = []
    bodies = defaultdict(list)
    for module, (_, tree) in sorted(trees.items()):
        for node in ast.walk(tree):
            if not isinstance(node, FUNCTIONS):
                continue
            row = {'module': module, 'function': node.name, 'line': node.lineno, 'score': branch_score(node)}
            functions.append(row)
            digest, size = function_body_fingerprint(node)
            if size >= DUPLICATE_MIN_NODES:
                bodies[digest].append({**row, 'ast_nodes': size})
    functions.sort(key=lambda row: (-row['score'], row['module'], row['function'], row['line']))
    count = len(functions)
    repeated = [group for group in bodies.values() if len({row['module'] for row in group}) > 1]
    return {'functions': count, 'branch_score_max': functions[0]['score'] if count else None,
            'branch_score_p90': functions[count - (9 * count + 9) // 10]['score'] if count else None,
            'function_scores': functions, 'cross_module_duplicate_groups': repeated}


def source_metrics(files):
    trees = {module_name(Path(path).relative_to('src')): (path, ast.parse(data, filename=path))
             for path, data in sorted(files.items()) if path.startswith('src/') and path.endswith('.py')}
    evidence = {module: ImportEvidence(module, path, tree, trees) for module, (path, tree) in trees.items()}
    for analyzer in evidence.values():
        analyzer.collect_assignments()
    resolve_export = export_resolver(evidence)
    for analyzer in evidence.values():
        analyzer.collect_accesses(resolve_export)
    edge_sites = [row for analyzer in evidence.values() for row in analyzer.edges]
    edges = {(row['origin'], row['target']) for row in edge_sites}
    original_edges = {(module, dependency) for module, (path, tree) in trees.items()
                      for dependency in static_imports(module, path, tree, trees.keys())}
    ordinary_edges = {(row['origin'], row['target']) for row in edge_sites if row['kind'] != 'LITERAL_MODULE_IMPORT'}
    if original_edges != ordinary_edges:
        raise ValueError('The detailed import audit disagrees with the established static import scope')
    cycles = dependency_cycles(edges)
    cycle_members = {module: index for index, group in enumerate(cycles) for module in group}
    cycle_sites = [row for row in edge_sites if row['origin'] in cycle_members
                   and cycle_members[row['origin']] == cycle_members.get(row['target'])]
    private = [row for analyzer in evidence.values() for row in analyzer.private]
    kinds = Counter(row['kind'] for row in private)
    return {'modules': len(trees), 'internal_static_edges': sorted(edges), 'static_cycles': cycles,
            'cycle_import_sites': cycle_sites, 'private_reference_sites': private,
            'private_references_by_kind': dict(sorted(kinds.items())),
            'private_import_statements': len({(row['path'], row['line']) for row in private if row['kind'] == 'FROM_IMPORT'}),
            'dynamic_module_imports': [row for analyzer in evidence.values() for row in analyzer.dynamic],
            **ast_metrics(trees)}


def measures(repository, ref):
    revision = git(repository, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode().strip()
    files = source_files(repository, revision, ANALYZED_ROOTS)
    return {'commit': revision,
            'file_counts': {root: sum(path.startswith(root + '/') for path in files) for root in ANALYZED_ROOTS},
            'source_tree_sha256': sha256(json.dumps({path: sha256(data).hexdigest() for path, data in files.items()
                                                   if path.startswith('src/')}, sort_keys=True).encode()).hexdigest(),
            **source_metrics(files)}


def line_changes(repository, base, candidate):
    result = {root: Counter() for root in ANALYZED_ROOTS}
    data = git(repository, 'diff', '--numstat', '--no-renames', base, candidate, '--', *ANALYZED_ROOTS)
    for row in data.decode().splitlines():
        add, remove, path = row.split('\t', 2)
        root = next((item for item in ANALYZED_ROOTS if path.startswith(item + '/')), None)
        if root:
            result[root].update({'added_lines': int(add) if add != '-' else 0,
                                 'removed_lines': int(remove) if remove != '-' else 0,
                                 'binary_files': int(add == '-')})
    return {key: {field: counts[field] for field in ('added_lines', 'removed_lines', 'binary_files')}
            for key, counts in result.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', type=Path, default=Path.cwd())
    parser.add_argument('--baseline', required=True)
    parser.add_argument('--candidate', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    baseline, candidate = (measures(args.repository, ref) for ref in (args.baseline, args.candidate))
    payload = {'schema': 'research-source-architecture-audit-v1', 'baseline': baseline, 'candidate': candidate,
               'git_line_changes': line_changes(args.repository, baseline['commit'], candidate['commit']),
               'measurement_scope': 'All tracked Python files in src, including package initializers, function-local '
                                    'and type-checking imports, and literal resolvable dynamic module imports',
               'private_scope': 'Single-underscore names imported or referenced through a resolvable internal alias. '
                                'Reflective or data-dependent targets are outside static resolution.',
               'complexity_definition': 'Existing V2 Phase 10 AST branch score, excluding nested scopes',
               'duplicate_minimum_ast_nodes': DUPLICATE_MIN_NODES}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for row in (baseline, candidate):
        print(row['commit'][:12], row['modules'], len(row['internal_static_edges']),
              [len(group) for group in row['static_cycles']], len(row['private_reference_sites']),
              row['branch_score_max'], row['branch_score_p90'])


if __name__ == '__main__':
    main()
