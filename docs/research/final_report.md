# Census 終態查核

|欄位|PRESENT|NOT_IN_SOURCES|NOT_APPLICABLE|NEEDS_RESEARCHER_DECISION|UNRESOLVED|UNRESOLVED_ORIGINAL_MISSING|
|---|---:|---:|---:|---:|---:|---:|
|coordinates|8|53|0|3|0|1|
|deposit_type|2|4|0|46|0|0|
|development_stage|0|10|0|20|0|0|
|el_ceo2|0|21|0|10|0|5|
|el_dy2o3|0|15|0|11|0|2|
|el_er2o3|0|22|0|10|0|5|
|el_eu2o3|0|22|0|8|0|4|
|el_gd2o3|0|20|0|8|0|4|
|el_ho2o3|0|27|0|10|0|5|
|el_la2o3|0|23|0|8|0|4|
|el_lu2o3|0|18|0|9|0|5|
|el_nd2o3|0|16|0|13|0|2|
|el_pr6o11|0|12|0|13|0|2|
|el_sm2o3|0|22|0|7|0|4|
|el_tb4o7|0|14|0|11|0|2|
|el_tm2o3|0|21|0|9|0|5|
|el_y2o3|0|17|0|15|0|5|
|el_yb2o3|0|16|0|10|0|5|
|elements_reported|0|8|0|5|0|3|
|forecast_annual_output|0|0|0|37|0|0|
|hree_dytb|0|25|0|17|0|3|
|inf_ore_mt|0|9|0|9|0|2|
|inf_treo_grade|0|12|0|15|0|3|
|inf_treo_kt|0|20|0|17|0|5|
|issuer_website|0|5|0|14|0|0|
|latest_announcement|0|1|0|8|0|0|
|latest_study|0|35|0|35|0|1|
|listing|0|5|0|4|0|0|
|magnet_reo|0|32|0|7|0|3|
|mi_ore_mt|0|13|0|14|0|3|
|mi_treo_grade|0|13|0|19|0|3|
|mi_treo_kt|0|17|0|18|0|5|
|mre_cutoff|0|6|0|8|0|2|
|mre_date|0|5|0|8|0|3|
|mre_scope|0|2|0|11|0|2|
|ndpr|0|21|0|15|0|3|
|planned_start|0|0|0|53|0|0|
|product|0|0|0|35|0|0|
|tenements|6|0|0|20|0|0|

## 待決定事項
維持現行規則的增量均為 0。試算僅限附註展示，不影響正式研究。
- all_fields 是否另列不同估算或試驗範圍的原報組成，保留各自分母？ 涉及 155 格，試算 10 格
  - AU-1345edd8165c10930e94 mi_ore_mt 6ac5af9c7df29cc8808ad17322b84a414fcfb3a5f9ff47127be1de5edf55d224 p.15 Measured                    4.9                     3.2                      13                     26.1
  - AU-1345edd8165c10930e94 mi_treo_grade d02c9266e500ee396195a299e15436f4faef5613c2a6393ea6493a6e7c7a5d6f p.15 Measured                    4.9                     3.2                      13                     26.1
  - AU-14f7cb8ca1fcd58f536c magnet_reo abd44d8d94bc3bf89e8186d260982e8652d723e3eca2b571bc6c96d4ab8569a1 p.1 Rare Earth Potential Identified at Central Gawler Project
- all_fields 是否另列未確定欄義的原表片段及原始標籤？ 涉及 81 格，試算 5 格
  - AU-0098e17a63e7c05c213f listing 89467aedb62238c6a98902633fba1bcaf4ccd0f081beaa736facf71533ac3864 p.17 Cobra also holds a significant shareholding in Barton Gold (ASX: BDG), following the 2025 sale of its non-core gold
  - AU-14f7cb8ca1fcd58f536c mre_scope abd44d8d94bc3bf89e8186d260982e8652d723e3eca2b571bc6c96d4ab8569a1 p.1 Rare Earth Potential Identified at Central Gawler Project
  - AU-14f7cb8ca1fcd58f536c ndpr abd44d8d94bc3bf89e8186d260982e8652d723e3eca2b571bc6c96d4ab8569a1 p.1 Rare Earth Potential Identified at Central Gawler Project
- all_fields 是否增列不同於既有欄位定義的原文描述？ 涉及 62 格，試算 2 格
  - AU-0098e17a63e7c05c213f development_stage 89467aedb62238c6a98902633fba1bcaf4ccd0f081beaa736facf71533ac3864 p.2 This MRE will underpin the Scoping Study and provides the foundation for our five-pillar development strategy.
  - AU-0098e17a63e7c05c213f latest_study 89467aedb62238c6a98902633fba1bcaf4ccd0f081beaa736facf71533ac3864 p.2 This MRE will underpin the Scoping Study and provides the foundation for our five-pillar development strategy.
  - AU-0098e17a63e7c05c213f planned_start 89467aedb62238c6a98902633fba1bcaf4ccd0f081beaa736facf71533ac3864 p.4 These planning windows are indicative and do not constitute a committed construction or production timetable.
- all_fields 是否並列多份估算的完整欄組，保留單表範圍？ 涉及 67 格，試算 0 格
  - AU-75fe0f1a81005bd19586 el_ceo2 9d23cfd05efad75d66ec9c2e86b701876f7bdbde332cc6b22a4fb8005fca6481 p.8 and BPM releasing to the ASX a JORC compliant Mineral Resource Estimation (MRE) of 20 million
  - AU-75fe0f1a81005bd19586 el_dy2o3 9d23cfd05efad75d66ec9c2e86b701876f7bdbde332cc6b22a4fb8005fca6481 p.8 and BPM releasing to the ASX a JORC compliant Mineral Resource Estimation (MRE) of 20 million
  - AU-75fe0f1a81005bd19586 el_er2o3 9d23cfd05efad75d66ec9c2e86b701876f7bdbde332cc6b22a4fb8005fca6481 p.8 and BPM releasing to the ASX a JORC compliant Mineral Resource Estimation (MRE) of 20 million
- all_fields 是否另列發行人或區域層級資料，明示沒有單案歸屬？ 涉及 44 格，試算 0 格
  - AU-176852ef1348ac10d154 latest_study 51f880cf3d1e2ea890434886739d82500c0b3bb9d0fa4131a1b2376ccbac79b9 p.38 Table 5: Goschen DFS Ore Reserves subset of global Company Ore Reserves as at 30 June 2026
  - AU-2262a37ca19531f08da3 product 7e80a7f29787898f9c422bde35d14337651c5975c3e7e6cda06968721bff2a79 p.29 • Accelerated Scale up Testing at ANSTO - 2.5t Metallurgical Core 3. Refer to ASX Announcement High Quality MREC produced
  - AU-2a3a86a4d971e9f9838d development_stage 99233befa81a1e193848122f00dfaa25079d0b2adbc2f19ef96326ca63c38f2a p.17 Table 1.12 DFS REO Price Assumptions ................................................................................................... 52
- all_fields 是否另列未區分資源類別的原報總數？ 涉及 42 格，試算 0 格
  - AU-176852ef1348ac10d154 inf_treo_grade 77097e83c9434efe3ce797b8400aa1b5159d152a66994db3425a5ad86e03f4e4 p.17 Table 1: Nowie Mineral Resource estimate (Inferred)
  - AU-176852ef1348ac10d154 inf_treo_kt 77097e83c9434efe3ce797b8400aa1b5159d152a66994db3425a5ad86e03f4e4 p.17 Table 1: Nowie Mineral Resource estimate (Inferred)
  - AU-216d0983f6892f9b58f9 inf_treo_kt 452dabd702e88c0841c2d029af2127e215e52c2ae9d1144ebe6731f880cde491 p.97 Total 278.80 482.64 171.40 311.24 7.04
- all_fields 是否另列僅有原件定位、未證明欄位用途的線索？ 涉及 15 格，試算 0 格
  - AU-329908ab8d4c1d1d3e03 latest_announcement af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5 p.27 1 Effective date for Grants, BP33 and TSF/stockpiles is 30 April 2025.
  - AU-3eaa906d8230334ef698 issuer_website 1f5e83ea28b7b59ef46355ecb6d3f7d47d4eb88adcc7c0e4502f60362cab5b74 p.50 Assurance Standards Board website at: https://www.auasb.gov.au/admin/file/content102/c3/ar2_2020.pdf This
  - AU-4286ab9c245effb445ff issuer_website fa734539ef761f002e7d8ab700c2efcfdb2fd2d8c7be2680e4dea481f19d927c p.17 at www.ragusaminerals.com.au or contact us via admin@ragusaminerals.com.au.
- all_fields 是否另列日期未證實的來源索引，不納入截日統計？ 涉及 13 格，試算 0 格
  - AU-1c907e00c797bf8b3ce1 latest_study 1c89734fa687ee61b1ed2457de9de276987eb9b8ffc7dc8b084721b680cc584c p.42 (1) Performance Options vest upon completion of a scoping study on a Project (prepared in accordance with the guidelines
  - AU-3eb7131e4daea18a60a0 planned_start 9976b3edf18cfcca78d849be1ec54d3d1b164a25a680a9b448f5acc7d773ea76 p.4 studies on the critical path. Construction and commissioning are expected to take 10–12 months after approvals
  - AU-447261eed0e81eae88bf development_stage bcb0308c322a3da4296997cabc57700c2db8273c0d2bcf30fb0094dbd9ab6616 p.15 ACDC Scoping Study: Phase 1 produces rare earth mineral concentrate (REMC); Phase 2 produces mixed rare earth oxide (MREO). Phase 1 revenue mix ~40% HMC / ~60% REMC. Mineral sands projects provide dual product
- deposit:pegmatite 是否將明示礦床類型的 pegmatite 納入展示詞彙（草案 deposit_pegmatite），排除礦物清單與文獻引用？ 涉及 9 格，試算 0 格
  - AU-1345edd8165c10930e94 deposit_type 4cfc91f490efb587a449bbc14ecb5045abbc0be99cd8bb2a8b5940228d5315b6 p.22 Th, U and P signature of the pegmatite units are distinctly different from typical Nolans Bore type mineralisation and unless the pegmatite is internal
  - AU-203b4d90e5c23a323610 deposit_type 9c4f1f01212bbc65471d4bcb1806688390ed5aba16ce958a5fcbb0f51e8a9471 p.16 ratios and elevated yttrium — consistent with a highly evolved pegmatite system, and has since been reviewing and
  - AU-2af694147ae21c393820 deposit_type 2216995c003de902672e4cb90be0b6d3049e94dd5f812b92b9c970029ae4cb23 p.19 for potential pegmatite repetitions at greater depth below the surveys, will be progressed during FY25 to permit drill testing
- all_fields 同版或同日多值是否依原報段落與用途並列展示？ 涉及 5 格，試算 0 格
  - AU-329908ab8d4c1d1d3e03 planned_start af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5 p.39 • Stage 2 involves construction of a hydrometallurgical plant producing up to 15,000 tonnes per annum of MREC at
  - AU-3651cf8448b9227adcf5 tenements 245f282102453bf6dc97056eba1ac4b889f8d506d07b5515bc354caec94ab170 p.21 Scott Bishop (2004) First Combined (C104/2003) Annual Report for E63/816 Sheoak Hill East and E63/817 Sheoak Hill for
  - AU-7537d9555628040fab40 development_stage af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5 p.44 quality glass, in particular solar photovoltaic (PV) glass used in solar modules. The 2023 updated DFS was based
- AU-3eaa906d8230334ef698 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-3eaa906d8230334ef698 forecast_annual_output 1f5e83ea28b7b59ef46355ecb6d3f7d47d4eb88adcc7c0e4502f60362cab5b74 p.1 CAPRICE RESOURCES LTD
  - AU-3eaa906d8230334ef698 planned_start 1f5e83ea28b7b59ef46355ecb6d3f7d47d4eb88adcc7c0e4502f60362cab5b74 p.1 CAPRICE RESOURCES LTD
  - AU-3eaa906d8230334ef698 product 1f5e83ea28b7b59ef46355ecb6d3f7d47d4eb88adcc7c0e4502f60362cab5b74 p.1 CAPRICE RESOURCES LTD
- AU-41ee0148c804293cfc39 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-41ee0148c804293cfc39 forecast_annual_output eba3ca8ecb4a5a29f0db08fd4432585f3ea31bd34ec1950ea8e06735c90ec24c p.1 GDM adds potential for Lithium, REE at its Cape Project
  - AU-41ee0148c804293cfc39 planned_start eba3ca8ecb4a5a29f0db08fd4432585f3ea31bd34ec1950ea8e06735c90ec24c p.1 GDM adds potential for Lithium, REE at its Cape Project
  - AU-41ee0148c804293cfc39 product eba3ca8ecb4a5a29f0db08fd4432585f3ea31bd34ec1950ea8e06735c90ec24c p.1 GDM adds potential for Lithium, REE at its Cape Project
- AU-430f216ca620b69af5f9 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-430f216ca620b69af5f9 forecast_annual_output 773be501babb87dc78ba444e8fc0d914d7b0fb0df4333679e3ef016c4a7a5b49 p.1 Mining Notices                                                       DEPARTMENT OF
  - AU-430f216ca620b69af5f9 planned_start 773be501babb87dc78ba444e8fc0d914d7b0fb0df4333679e3ef016c4a7a5b49 p.1 Mining Notices                                                       DEPARTMENT OF
  - AU-430f216ca620b69af5f9 product 773be501babb87dc78ba444e8fc0d914d7b0fb0df4333679e3ef016c4a7a5b49 p.1 Mining Notices                                                       DEPARTMENT OF
- AU-645024d708baf5b52bc2 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-645024d708baf5b52bc2 forecast_annual_output 6717020aed000ca4430cb18b73243ce306dd495995a92916c9acc7a651afacaf p.1 For personal use only
  - AU-645024d708baf5b52bc2 planned_start 6717020aed000ca4430cb18b73243ce306dd495995a92916c9acc7a651afacaf p.1 For personal use only
  - AU-645024d708baf5b52bc2 product 6717020aed000ca4430cb18b73243ce306dd495995a92916c9acc7a651afacaf p.1 For personal use only
- AU-6a5615e0ed95d955c2dd 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-6a5615e0ed95d955c2dd forecast_annual_output 24310293a028482c34bb289de1ddfb1ff05db1677385b9017593336fd131f08a p.1 For personal use only
  - AU-6a5615e0ed95d955c2dd planned_start 24310293a028482c34bb289de1ddfb1ff05db1677385b9017593336fd131f08a p.1 For personal use only
  - AU-6a5615e0ed95d955c2dd product 24310293a028482c34bb289de1ddfb1ff05db1677385b9017593336fd131f08a p.1 For personal use only
- AU-70fc8a7de18ad8209c32 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-70fc8a7de18ad8209c32 forecast_annual_output 06916f0c5d2b6e1c52d38f04cfcab7f17d95d23f77bf5d12389d351a37b2205a p.1 Charley Creek North-East Project
  - AU-70fc8a7de18ad8209c32 planned_start 06916f0c5d2b6e1c52d38f04cfcab7f17d95d23f77bf5d12389d351a37b2205a p.1 Charley Creek North-East Project
  - AU-70fc8a7de18ad8209c32 product 06916f0c5d2b6e1c52d38f04cfcab7f17d95d23f77bf5d12389d351a37b2205a p.1 Charley Creek North-East Project
- AU-7135b2eb1d3f193da9a6 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-7135b2eb1d3f193da9a6 forecast_annual_output 51ff774dd9d5714f5009a9e5deb1cee77eaf3e13a3a9325f2fb9db687d63ef6c p.1 Mining exploration entity or oil and gas exploration entity
  - AU-7135b2eb1d3f193da9a6 planned_start 51ff774dd9d5714f5009a9e5deb1cee77eaf3e13a3a9325f2fb9db687d63ef6c p.1 Mining exploration entity or oil and gas exploration entity
  - AU-7135b2eb1d3f193da9a6 product 51ff774dd9d5714f5009a9e5deb1cee77eaf3e13a3a9325f2fb9db687d63ef6c p.1 Mining exploration entity or oil and gas exploration entity
- AU-97137ef07af49e3607b2 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-97137ef07af49e3607b2 forecast_annual_output e6bed25382926c6dc85a982e9f8831d70f681fe64782283f4825b00947f650e0 p.1 Charley Creek North Project
  - AU-97137ef07af49e3607b2 planned_start e6bed25382926c6dc85a982e9f8831d70f681fe64782283f4825b00947f650e0 p.1 Charley Creek North Project
  - AU-97137ef07af49e3607b2 product e6bed25382926c6dc85a982e9f8831d70f681fe64782283f4825b00947f650e0 p.1 Charley Creek North Project
- AU-a9b72e86940271be45a3 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-a9b72e86940271be45a3 forecast_annual_output 9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425 p.1 For personal use only
  - AU-a9b72e86940271be45a3 planned_start 9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425 p.1 For personal use only
  - AU-a9b72e86940271be45a3 product 9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425 p.1 For personal use only
- AU-b3ae34ac85d16018bd4b 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
  - AU-b3ae34ac85d16018bd4b forecast_annual_output 606cc24f03762ba4f73cd78e552127f5bc557195a9f1bae7d4f17c638f6a11a8 p.1 ASX ANNOUNCEMENT
  - AU-b3ae34ac85d16018bd4b planned_start 606cc24f03762ba4f73cd78e552127f5bc557195a9f1bae7d4f17c638f6a11a8 p.1 ASX ANNOUNCEMENT
  - AU-b3ae34ac85d16018bd4b product 606cc24f03762ba4f73cd78e552127f5bc557195a9f1bae7d4f17c638f6a11a8 p.1 ASX ANNOUNCEMENT
- AU-b50a5b57669586191c33 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
- AU-cefbde90dc34312547d3 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
- AU-d0ce731e1d8198ffaf58 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
- AU-ee5ca893d12883df35f1 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
- AU-f81823bd8ba271840345 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 3 格，試算 0 格
- deposit:mineral_sands 是否將明示礦床類型的 mineral sands 納入展示詞彙（草案 deposit_mineral_sands），排除礦物清單與文獻引用？ 涉及 3 格，試算 0 格
- AU-12cc237ae66c7a6508ca 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-3651cf8448b9227adcf5 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-4286ab9c245effb445ff 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-574465211976ec57b1ef 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-75fe0f1a81005bd19586 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-785536db5ff12c25350d 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-7c198d219aa1db3e291f 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-a8258e4989c7bd95b7af 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-c5e94422a89a23f82408 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-cc4e217a90b7123dce0a 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-d0827cf51def7e0014fc 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-d2cd77f89298d6dae330 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- AU-d99cf357d160df73387c 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 2 格，試算 0 格
- deposit:carbonatite 是否將明示礦床類型的 carbonatite 納入展示詞彙（草案 deposit_carbonatite），排除礦物清單與文獻引用？ 涉及 2 格，試算 0 格
- deposit:clay_hosted 是否將明示礦床類型的 clay-hosted 納入展示詞彙（草案 deposit_clay_hosted），排除礦物清單與文獻引用？ 涉及 2 格，試算 0 格
- deposit:laterite 是否將明示礦床類型的 laterite 納入展示詞彙（草案 deposit_laterite），排除礦物清單與文獻引用？ 涉及 2 格，試算 0 格
- deposit:monazite 是否將明示礦床類型的 monazite 納入展示詞彙（草案 deposit_monazite），排除礦物清單與文獻引用？ 涉及 2 格，試算 0 格
- deposit:regolith_hosted 是否將明示礦床類型的 regolith hosted 納入展示詞彙（草案 deposit_regolith_hosted），排除礦物清單與文獻引用？ 涉及 2 格，試算 0 格
- deposit:xenotime 是否將明示礦床類型的 xenotime 納入展示詞彙（草案 deposit_xenotime），排除礦物清單與文獻引用？ 涉及 2 格，試算 0 格
- AU-0098e17a63e7c05c213f 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 1 格，試算 0 格
- AU-2262a37ca19531f08da3 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 1 格，試算 0 格
- AU-2af694147ae21c393820 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 1 格，試算 0 格
- AU-68da41afe874c3bd66d4 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 1 格，試算 0 格
- AU-8f3fe174a998d20ee4cf 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 1 格，試算 0 格
- AU-a8258e4989c7bd95b7af 同一登記範圍有多個官方點，是否按圖層並列位置及各自的座標基準？ 涉及 1 格，試算 0 格
- AU-d1aeb21e18e60fe8e32e 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 1 格，試算 0 格
- AU-ee34781b030807146e64 未能確定研究階段時，是否另列有具名產品或時程的早期情境？ 涉及 1 格，試算 0 格
- AU-ee5ca893d12883df35f1 同一登記範圍有多個官方點，是否按圖層並列位置及各自的座標基準？ 涉及 1 格，試算 0 格
- deposit:clay_hosted 是否將明示礦床類型的 clay hosted 納入展示詞彙（草案 deposit_clay_hosted），排除礦物清單與文獻引用？ 涉及 1 格，試算 0 格
- deposit:placer 是否將明示礦床類型的 placer 納入展示詞彙（草案 deposit_placer），排除礦物清單與文獻引用？ 涉及 1 格，試算 0 格

## table_reconcile_failures
- 436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:native:7:12 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['2548999.0', '2549001.0'], 'total': ['3436999.5', '3437000.5'], 'ok': False}]} {'436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:ocr:7:12': 'FAIL'}
- 436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:native:16:3 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['2548999.0', '2549001.0'], 'total': ['3436999.5', '3437000.5'], 'ok': False}]} {'436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:ocr:16:4': 'FAIL', '436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:ocr:16:22': 'PASS'}
- 436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:ocr:7:12 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['2548999.0', '2549001.0'], 'total': ['3436999.5', '3437000.5'], 'ok': False}]} {'436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:native:7:12': 'FAIL'}
- 436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:ocr:16:4 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['2548999.0', '2549001.0'], 'total': ['3436999.5', '3437000.5'], 'ok': False}]} {'436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:native:16:3': 'FAIL', '436db5f42cee6172bdb0efc023e997138c0c3eb8b979af60e2b60411b9cde095:native:16:21': 'PASS'}
- 4ff41a689a2b5fea5d430214da4fa3c1952c2927957ce57086a182b07daf0f34:native:40:2 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['222.0', '224.0'], 'total': ['219.5', '220.5'], 'ok': False}]} {}
- 6ac5af9c7df29cc8808ad17322b84a414fcfb3a5f9ff47127be1de5edf55d224:native:15:17 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['54.85', '56.95'], 'total': ['55.5', '56.5'], 'ok': True}, {'role': 'treo_kt', 'sum': ['8.05', '8.35'], 'total': ['2.55', '2.65'], 'ok': False}]} {'6ac5af9c7df29cc8808ad17322b84a414fcfb3a5f9ff47127be1de5edf55d224:ocr:15:23': 'NOT_APPLICABLE', '6ac5af9c7df29cc8808ad17322b84a414fcfb3a5f9ff47127be1de5edf55d224:ocr:15:42': 'NOT_APPLICABLE'}
- 6fc10fc0475c5572ae75a4b36099526c8ecea7ecfe790f07a80e495487fbad7e:native:9:6 {'status': 'FAIL', 'checks': [{'role': 'treo_kt', 'sum': ['1402.5', '1403.5'], 'total': ['1143.5', '1144.5'], 'ok': False}]} {'6fc10fc0475c5572ae75a4b36099526c8ecea7ecfe790f07a80e495487fbad7e:ocr:9:9': 'NOT_APPLICABLE', '6fc10fc0475c5572ae75a4b36099526c8ecea7ecfe790f07a80e495487fbad7e:ocr:9:25': 'NOT_APPLICABLE'}
- 6fc10fc0475c5572ae75a4b36099526c8ecea7ecfe790f07a80e495487fbad7e:native:10:15 {'status': 'FAIL', 'checks': [{'role': 'treo_kt', 'sum': ['880.5', '881.5'], 'total': ['649.5', '650.5'], 'ok': False}]} {'6fc10fc0475c5572ae75a4b36099526c8ecea7ecfe790f07a80e495487fbad7e:ocr:10:9': 'NOT_APPLICABLE', '6fc10fc0475c5572ae75a4b36099526c8ecea7ecfe790f07a80e495487fbad7e:ocr:10:16': 'NOT_APPLICABLE'}
- 82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097:native:2:11 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['528.5', '531.5'], 'total': ['529.5', '530.5'], 'ok': True}, {'role': 'treo_kt', 'sum': ['3.65', '3.95'], 'total': ['1.35', '1.45'], 'ok': False}]} {'82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097:ocr:2:9': 'FAIL', '82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097:ocr:2:46': 'NOT_APPLICABLE'}
- 82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097:native:6:5 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['528.5', '531.5'], 'total': ['529.5', '530.5'], 'ok': True}, {'role': 'treo_kt', 'sum': ['3.65', '3.95'], 'total': ['1.35', '1.45'], 'ok': False}]} {'82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097:ocr:6:8': 'NOT_APPLICABLE'}
- 82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097:ocr:2:9 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['528.5', '531.5'], 'total': ['529.5', '530.5'], 'ok': True}, {'role': 'treo_kt', 'sum': ['3.65', '3.95'], 'total': ['1.35', '1.45'], 'ok': False}]} {'82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097:native:2:11': 'FAIL', '82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097:native:2:38': 'NOT_APPLICABLE'}
- 9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425:native:11:16 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['777999.0', '778001.0'], 'total': ['778999.5', '779000.5'], 'ok': False}]} {'9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425:ocr:11:38': 'FAIL'}
- 9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425:native:12:29 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['0.25', '0.35'], 'total': ['4.25', '4.35'], 'ok': False}]} {'9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425:ocr:12:20': 'NOT_APPLICABLE'}
- 9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425:ocr:11:38 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['777999.0', '778001.0'], 'total': ['778999.5', '779000.5'], 'ok': False}]} {'9e263ac3d2b1ef16e79da666295aa6dac391b85cf633a3b996fb3f9dbbefc425:native:11:16': 'FAIL'}
- ae8825f63b7ce1ac8bb26e0406fb9c75adf12fe31b8a86658a33fff4715f1766:native:7:3 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['222.0', '224.0'], 'total': ['219.5', '220.5'], 'ok': False}]} {}
- af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:native:21:33 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['12.50', '12.70'], 'total': ['32.55', '32.65'], 'ok': False}]} {'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:ocr:21:41': 'NOT_APPLICABLE'}
- af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:native:27:30 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['48.125', '48.335'], 'total': ['48.45', '48.55'], 'ok': False}]} {'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:ocr:27:30': 'FAIL', 'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:ocr:27:39': 'NOT_APPLICABLE'}
- af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:native:36:31 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['1175.20', '1176.40'], 'total': ['1169.5', '1170.5'], 'ok': False}]} {'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:ocr:36:36': 'FAIL', 'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:ocr:36:43': 'NOT_APPLICABLE'}
- af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:ocr:27:30 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['48.125', '48.335'], 'total': ['48.45', '48.55'], 'ok': False}]} {'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:native:27:30': 'FAIL', 'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:native:27:39': 'NOT_APPLICABLE'}
- af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:ocr:36:36 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['1175.20', '1176.40'], 'total': ['1169.5', '1170.5'], 'ok': False}]} {'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:native:36:31': 'FAIL', 'af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5:native:36:39': 'NOT_APPLICABLE'}
- bcb0308c322a3da4296997cabc57700c2db8273c0d2bcf30fb0094dbd9ab6616:native:19:6 {'status': 'FAIL', 'checks': [{'role': 'treo_kt', 'sum': ['5.30', '5.50'], 'total': ['2.65', '2.75'], 'ok': False}]} {}
- c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:native:7:12 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['2548999.0', '2549001.0'], 'total': ['3436999.5', '3437000.5'], 'ok': False}]} {'c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:ocr:7:12': 'FAIL'}
- c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:native:16:3 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['2548999.0', '2549001.0'], 'total': ['3436999.5', '3437000.5'], 'ok': False}]} {'c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:ocr:16:4': 'FAIL', 'c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:ocr:16:22': 'PASS'}
- c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:ocr:7:12 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['2548999.0', '2549001.0'], 'total': ['3436999.5', '3437000.5'], 'ok': False}]} {'c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:native:7:12': 'FAIL'}
- c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:ocr:16:4 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['2548999.0', '2549001.0'], 'total': ['3436999.5', '3437000.5'], 'ok': False}]} {'c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:native:16:3': 'FAIL', 'c016a2d9fae34fa766a461d7011c18bc56db0a43f843949807e039cb91df6e77:native:16:22': 'PASS'}
- c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:native:7:3 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['55099999.0', '55100001.0'], 'total': ['55024999.5', '55025000.5'], 'ok': False}]} {'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:ocr:7:4': 'NOT_APPLICABLE', 'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:ocr:7:10': 'FAIL'}
- c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:native:7:12 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['265599999.0', '265600001.0'], 'total': ['265614999.5', '265615000.5'], 'ok': False}]} {'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:ocr:7:4': 'NOT_APPLICABLE', 'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:ocr:7:10': 'FAIL'}
- c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:ocr:6:5 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['176521999.5', '176522000.5'], 'total': ['320639999.5', '320640000.5'], 'ok': False}]} {'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:native:6:3': 'PASS'}
- c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:ocr:7:10 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['140999999.5', '141000000.5'], 'total': ['265614999.5', '265615000.5'], 'ok': False}]} {'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:native:7:3': 'FAIL', 'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:native:7:12': 'FAIL'}
- c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:ocr:8:2 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['35484999.5', '35485000.5'], 'total': ['55024999.5', '55025000.5'], 'ok': False}]} {'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:native:8:2': 'BLOCKED', 'c5561e8d0d8c06d2c2579c3c44ce5906bb62841f5cd3b9e142f13e8160531f84:native:8:14': 'BLOCKED'}
- d02c9266e500ee396195a299e15436f4faef5613c2a6393ea6493a6e7c7a5d6f:native:15:17 {'status': 'FAIL', 'checks': [{'role': 'ore_mt', 'sum': ['54.85', '56.95'], 'total': ['55.5', '56.5'], 'ok': True}, {'role': 'treo_kt', 'sum': ['8.05', '8.35'], 'total': ['2.55', '2.65'], 'ok': False}]} {'d02c9266e500ee396195a299e15436f4faef5613c2a6393ea6493a6e7c7a5d6f:ocr:15:27': 'NOT_APPLICABLE', 'd02c9266e500ee396195a299e15436f4faef5613c2a6393ea6493a6e7c7a5d6f:ocr:15:32': 'NOT_APPLICABLE'}

獨立覆核 PASS，完成 195/195，遺漏 0。
