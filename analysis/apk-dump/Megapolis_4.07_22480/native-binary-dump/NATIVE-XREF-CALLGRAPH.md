# Native xref and call-path analysis

This report uses the extracted, stripped `libaCity.so`. Function ranges come from `.ARM.exidx`; unnamed ranges are reported by address. Direct Thumb PIC string references and direct `bl`/`blx` edges are evidence. C++ virtual calls, Boost callbacks, and indirect JNI registration remain unresolved.

- Input: `analysis\apk-dump\Megapolis_4.07_22480\apk-contents\lib\armeabi-v7a\libaCity.so`
- SHA-256: `6513f1dd70fddf8614b0d484425a78c5b63170fbb27c1b14d0626732fa469310`
- `.text`: `0x28e6f8` .. `0x221c2f4`
- unwind-derived function ranges: `90196`
- relevant strings: `247`; direct string xrefs found: `147`

## Result relevant to the current blocker

The Java-facing `nativeInit` and `nativeSetPaths` wrappers do not directly reference the static downloader or named-storage diagnostic strings. The direct string references cluster in native framework functions around `0x0199xxxx`–`0x01a0xxxx` (revision/static-object state) and `0x0197xxxx` (object hierarchy loading). This supports the earlier boundary finding: removing Java HTTP behavior cannot remove the native validation state machine.

The wider Thumb literal-load scan recovers the `read_binary_information::load_statics` function at `0x1a3374c`; its `named_storage_read(1)` diagnostic is referenced at `0x1a3385c`, with the surrounding stages continuing through `0x1a3494e`. The sequence at `0x1a33878..0x1a3387e` reads a field from the storage object and compares it with requested version `2`; it is not the file-header check. The v2 branch constructs `sqc::named_storing::storage_repacker_2` at `0x1f678c0`, then `0x1a339c6..0x1a339d0` dispatches slot 1 with the `storage_file+0x10` subobject whose RTTI is `sqc::named_storing::storage_container`. That storage vtable's `+0x10` entry is `0x1f64c49` (code entry `0x1f64c48`), called with section id `500` and flags `0`; slot 1 then looks up section entry ids `1` and `2`, treating entry 2 as a 32-bit offset table for the NUL-terminated data in entry 1. The file path reads bytes in `0x8000` chunks, validates an 8-byte header with magic `abba` (`0x61626261`) and a storage-kind byte, then dispatches base-container slot 14 at `0x1f652ec`; its stream-container override is `0x1f65774`. Both converge on compact decoder `0x1f66aa2`, whose low 6 bits are a type tag and whose high 2 bits select a 1/2/4-byte little-endian payload before `storage_section` slot 6 creates typed entries. The remaining outer metadata and successful return path remain unverified.

## JNI root call edges

### `Java_com_socialquantum_acountry_GameMain_nativeInit` at `0xbc4574`

- call `0xbc4590` → `0xbc4288`; containing range `0xbc4288`
- call `0xbc45a0` → `0xbca1cc`; containing range `0xbca1cc`
- call `0xbc45ba` → `0xe659a0`; containing range `0xe65958`
- call `0xbc45d6` → `0xbc47c0`; containing range `0xbc47c0`
- call `0xbc45e2` → `0xe659e0`; containing range `0xe65958`
- call `0xbc45ee` → `0xe659e0`; containing range `0xe65958`
- call `0xbc45f4` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc45fe` → `0xbd3ec8`; containing range `0xbd3eac`
- call `0xbc4622` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc464a` → `0xe659a0`; containing range `0xe65958`
- call `0xbc4666` → `0xbc4800`; containing range `0xbc4800`
- call `0xbc4672` → `0xe659e0`; containing range `0xe65958`
- call `0xbc467e` → `0xe659e0`; containing range `0xe65958`
- call `0xbc469a` → `0xe659e0`; containing range `0xe65958`
- call `0xbc46b2` → `0xe659a0`; containing range `0xe65958`
- call `0xbc46ce` → `0xbc4800`; containing range `0xbc4800`
- call `0xbc46da` → `0xe659e0`; containing range `0xe65958`
- call `0xbc46e6` → `0xe659e0`; containing range `0xe65958`
- call `0xbc46ec` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc4704` → `0xe65aa4`; containing range `0xe65958`
- call `0xbc470a` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc4724` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc4732` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc473e` → `0xbd3ec8`; containing range `0xbd3eac`
- call `0xbc4744` → `0xe659c0`; containing range `0xe65958`
- call `0xbc4748` → `0xbbda08`; containing range `0xbbda08`

### `Java_com_socialquantum_acountry_GameMain_nativeSetPaths` at `0xbc4e74`

- call `0xbc4e96` → `0xbc4288`; containing range `0xbc4288`
- call `0xbc4ea8` → `0xbbd7b8`; containing range `0xbbd7b8`
- call `0xbc4eb2` → `0xbbd7b8`; containing range `0xbbd7b8`
- call `0xbc4ebc` → `0xbbd7b8`; containing range `0xbbd7b8`
- call `0xbc4ec8` → `0xbcc630`; containing range `0xbcc630`
- call `0xbc4ece` → `0xe659b0`; containing range `0xe65958`
- call `0xbc4ed4` → `0xe659b0`; containing range `0xe65958`
- call `0xbc4eda` → `0xe659b0`; containing range `0xe65958`
- call `0xbc4ef2` → `0xe659a0`; containing range `0xe65958`
- call `0xbc4f0e` → `0xbc47c0`; containing range `0xbc47c0`
- call `0xbc4f1a` → `0xe659e0`; containing range `0xe65958`
- call `0xbc4f26` → `0xe659e0`; containing range `0xe65958`
- call `0xbc4f2c` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc4f34` → `0xbd3ec8`; containing range `0xbd3eac`
- call `0xbc4f5a` → `0xe659b0`; containing range `0xe65958`
- call `0xbc4f68` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc4f80` → `0xe659b0`; containing range `0xe65958`
- call `0xbc4f86` → `0xe659b0`; containing range `0xe65958`
- call `0xbc4fa8` → `0xe659a0`; containing range `0xe65958`
- call `0xbc4fc4` → `0xbc4800`; containing range `0xbc4800`
- call `0xbc4fd0` → `0xe659e0`; containing range `0xe65958`
- call `0xbc4fdc` → `0xe659e0`; containing range `0xe65958`
- call `0xbc4ff8` → `0xe659e0`; containing range `0xe65958`
- call `0xbc5010` → `0xe659a0`; containing range `0xe65958`
- call `0xbc502c` → `0xbc4800`; containing range `0xbc4800`
- call `0xbc5038` → `0xe659e0`; containing range `0xe65958`
- call `0xbc5044` → `0xe659e0`; containing range `0xe65958`
- call `0xbc504a` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc5062` → `0xe65aa4`; containing range `0xe65958`
- call `0xbc5068` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc5082` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc5090` → `0xbbdd2c`; containing range `0xbbdd2c`
- call `0xbc509c` → `0xbd3ec8`; containing range `0xbd3eac`
- call `0xbc50a2` → `0xe659c0`; containing range `0xe65958`
- call `0xbc50a6` → `0xbbda08`; containing range `0xbbda08`

## String xrefs grouped by native function

### `0xa1d8d0..0xa20b5c`

- `0xa20362` → `0x2a9805d`: `backend_download_static_objects_complete_event` [thumb_pic_ldr_add_pc]
- `0xa2045e` → `0x2a9814b`: `server_config_provider_id` [thumb_pic_ldr_add_pc]
- `0xa20488` → `0x2a98165`: `server_config_game_server_ready_event` [thumb_pic_ldr_add_pc]
- `0xa204b2` → `0x2a9818b`: `server_config_no_game_servers_event` [thumb_pic_ldr_add_pc]
- `0xa204dc` → `0x2a981af`: `remote_static_objects_id` [thumb_pic_ldr_add_pc]
- `0xa20506` → `0x2a981c8`: `remote_static_objects_news_downloaded_event` [thumb_pic_ldr_add_pc]
- `0xa20530` → `0x2a981f4`: `remote_static_objects_client_ui_downloaded_event` [thumb_pic_ldr_add_pc]
- `0xa2055a` → `0x2a98225`: `remote_static_objects_external_bundles_downloaded_event` [thumb_pic_ldr_add_pc]

### `0xb9af88..0xb9ea08`

- `0xb9daae` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]

### `0xbd3c88..0xbd3cec`

- `0xbd3cb2` → `0x2addd80`: `N5boost3_bi6bind_tINS_10shared_ptrIN3sqc15sqc_data_streamEEENS_4_mfi3mf1IS5_NS3_9framework13sqc_frameworkERKSsEENS0_5list2INS0_5valueIPNS3_4city18sqc_city_frameworkEEENS_3argILi1EEEEEEE` [thumb_pic_ldr_add_pc]

### `0xc18060..0xc185bc`

- `0xc182a8` → `0x2a4c7a7`: `[city_framework] failed loading client_images_update` [thumb16_ldr_add_pc]
- `0xc18448` → `0x2a4c7dc`: `[city_framework] loading class hierarchy FAILED ` [thumb16_ldr_add_pc]

### `0xc185e0..0xc1a84c`

- `0xc186ce` → `0x2a4c837`: `city_framework::load_statics load_earth(1)` [thumb_pic_ldr_add_pc]
- `0xc186e0` → `0x2a4c837`: `city_framework::load_statics load_earth(1)` [thumb_pic_ldr_add_pc]
- `0xc1886c` → `0x2a4f5cd`: `[sqc_framework_base] ` [thumb_pic_ldr_add_pc]
- `0xc189f6` → `0x2a4c8c5`: `city_framework::load_statics load_options(2)` [thumb_pic_ldr_add_pc]
- `0xc18a06` → `0x2a4c8c5`: `city_framework::load_statics load_options(2)` [thumb_pic_ldr_add_pc]
- `0xc199c8` → `0x2a4cabf`: `city_framework::load_statics release_hierarhy_document(6)` [thumb_pic_ldr_add_pc]
- `0xc199e8` → `0x2a4cb38`: `city_framework::load_statics ->(leave)` [thumb_pic_ldr_add_pc]

### `0xc1a84c..0xc1ad30`

- `0xc1aa72` → `0x2a4cc66`: `[sqc_city_framework::load_request_map] Error load maps missing request_factory_map node` [thumb16_ldr_add_pc]
- `0xc1aaec` → `0x2a4ccbe`: `[sqc_city_framework::load_request_map] Can't read energy_providing_map, node not exsist` [thumb16_ldr_add_pc]
- `0xc1ab92` → `0x2a4cd16`: `[sqc_city_framework::load_request_map] Can't read missing water_providing_map, node not exsist` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc185e0`

### `0xc1ae38..0xc1b034`

- `0xc1aefc` → `0x2a4cb83`: `sqc_city_framework::load_max_count_sales: failed to parse - no data` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc1b034`

### `0xc1b0d4..0xc1b3a8`

- `0xc1b27c` → `0x2a4cff1`: `sqc_city_framework::load_quests_goals_update: failed to parse - no data` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc1b034`

### `0xc1b3a8..0xc1b730`

- `0xc1b5d0` → `0x2a4cd75`: `[city_framework] failed to related names - no data` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc1b034`

### `0xc20570..0xc20654`

- `0xc205da` → `0x2a4cf91`: `[ sqc_city_framework::add_downloaded_splash_bundle ] using customized splash screen is disabled` [thumb16_ldr_add_pc]

### `0xc20f9c..0xc212ec`

- `0xc21092` → `0x2a4d039`: `sqc_city_framework::load_quests_goals_update: cannot load goals_updates for ` [thumb_pic_ldr_add_pc]
- `0xc21192` → `0x2a4cff1`: `sqc_city_framework::load_quests_goals_update: failed to parse - no data` [thumb16_ldr_add_pc]

### `0xc8cae0..0xc8ceb0`

- `0xc8cb5a` → `0x2a50648`: `city_items.yml` [thumb_pic_ldr_add_pc]

### `0xdf5be8..0xdf5c4c`

- `0xdf5c12` → `0x2af7cf0`: `N5boost3_bi6bind_tIvNS_4_mfi3mf0IvN3sqc9framework23city_revision_error_msgEEENS0_5list1INS0_5valueIPS6_EEEEEE` [thumb_pic_ldr_add_pc]

### `0xe02618..0xe031a8`

- `0xe02a7c` → `0x2a5a0c8`: `city_revision_error_msg.yaml` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x322cd0`

### `0x13b3ea4..0x13b411c`

- `0x13b4044` → `0x2a7ce78`: `[sqc_city_framework::load_anonses_info] can't find 'anonses' attribute` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x155575c`

### `0x147260c..0x14726b8`

- `0x1472678` → `0x2b3e170`: `N5boost3_bi6bind_tIxNS_4_mfi4cmf1IxN3sqc4info26city_items_activity_configESsEENS0_5list2INS0_5valueIPKS6_EENS9_ISsEEEEEE` [thumb_pic_ldr_add_pc]

### `0x1566934..0x1566b24`

- `0x15669e0` → `0x2a8809f`: `sqc_city_framework::railroad_events_info::load: cannot get root node` [thumb16_ldr_add_pc]
- `0x1566a18` → `0x2a880e4`: `sqc_city_framework::railroad_events_info::load: cannot get node ` [thumb16_ldr_add_pc]
- `0x1566a58` → `0x2a880e4`: `sqc_city_framework::railroad_events_info::load: cannot get node ` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc185e0`

### `0x197632c..0x19767b0`

- `0x19763d2` → `0x2a95f10`: `sqc_object_info_provider::load_statics load_hierarchy parse yaml(1)` [thumb_pic_ldr_add_pc]
- `0x19763e4` → `0x2a95f10`: `sqc_object_info_provider::load_statics load_hierarchy parse yaml(1)` [thumb_pic_ldr_add_pc]
- `0x1976496` → `0x2a95fc1`: `sqc_object_info_provider::load_statics load_hierarchy class_factory(2)` [thumb_pic_ldr_add_pc]
- `0x19764a6` → `0x2a95fc1`: `sqc_object_info_provider::load_statics load_hierarchy class_factory(2)` [thumb_pic_ldr_add_pc]
- `0x19764d2` → `0x2a96008`: `sqc_object_info_provider::load_statics load_hierarchy drawing_provider(3)` [thumb_pic_ldr_add_pc]
- `0x19764e2` → `0x2a96008`: `sqc_object_info_provider::load_statics load_hierarchy drawing_provider(3)` [thumb_pic_ldr_add_pc]
- `0x1976504` → `0x2a96052`: `sqc_object_info_provider::load_statics load_hierarchy version_provider(4)` [thumb_pic_ldr_add_pc]
- `0x1976514` → `0x2a96052`: `sqc_object_info_provider::load_statics load_hierarchy version_provider(4)` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x13eb504`

### `0x1993c00..0x1993c40`

- `0x1993c0e` → `0x2a96bf8`: `revision.xml` [thumb_pic_ldr_add_pc]

### `0x1996238..0x1996878`

- `0x1996626` → `0x2a96c0d`: `[server_config] no static server, use default static server : ` [thumb16_ldr_add_pc]

### `0x1996a34..0x199714c`

- `0x1996c2a` → `0x2a9719c`: `[objects_downloader] check_revision: empty path for: ` [thumb_pic_ldr_add_pc]
- `0x1996c8c` → `0x2a971d2`: `[objects_downloader] check_revision: file is not exist: ` [thumb_pic_ldr_add_pc]
- `0x1996d02` → `0x2a9726c`: `[objects_downloader] check_revision: wrong file size: ` [thumb_pic_ldr_add_pc]
- `0x1996dfe` → `0x2a9721e`: `[objects_downloader] crc error for ` [thumb16_ldr_add_pc]
- `0x1996ee4` → `0x2a972af`: `[objects_downloader] skip check_revision for file (no checksum entry found): ` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19969a0`, `0x199c140`, `0x19a30b0`, `0x19a5cac`, `0x19a6ba4`, `0x19a7f6c`

### `0x1998420..0x1999d20`

- `0x1998be6` → `0x2a96d8b`: `[server_config] found server features for ` [thumb_pic_ldr_add_pc]
- `0x1998de0` → `0x2a96e5d`: `[server_config] using static server from settings: ` [thumb_pic_ldr_add_pc]
- `0x1998fde` → `0x2a96f02`: `[server_config] no server entry is found for: ` [thumb_pic_ldr_add_pc]
- `0x1999030` → `0x2a96f31`: `[server_config] no static_server entry is found for: ` [thumb_pic_ldr_add_pc]
- `0x19992e2` → `0x2a96fab`: `revisions` [thumb_pic_ldr_add_pc]

### `0x199a934..0x199b728`

- `0x199ae56` → `0x2a970d9`: `[objects_downloader] ` [thumb_pic_ldr_add_pc]
- `0x199b09e` → `0x2a9707b`: `[objects_downloader] have no size info for: ` [thumb_pic_ldr_add_pc]
- `0x199b0e6` → `0x2a970a8`: `[objects_downloader] start task ` [thumb_pic_ldr_add_pc]
- `0x199b170` → `0x2a970d9`: `[objects_downloader] ` [thumb_pic_ldr_add_pc]
- `0x199b1ce` → `0x2a970d9`: `[objects_downloader] ` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x199c140`, `0x19a5e90`, `0x19a6ba4`

### `0x199cbc4..0x199cd74`

- `0x199cc98` → `0x2a97342`: `[objects_downloader] check_static_objects_exist_in_bundle: all files exists` [thumb16_ldr_add_pc]
- `0x199ccec` → `0x2a972fd`: `[objects_downloader] check_static_objects_exist_in_bundle not found ` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19a30b0`

### `0x199da20..0x199dc10`

- `0x199da48` → `0x2a9742c`: `server_config_error` [thumb_pic_ldr_add_pc]
- `0x199da88` → `0x2a97454`: `download_static_object_error` [thumb_pic_ldr_add_pc]
- `0x199daa2` → `0x2a974ae`: `game_revision_error` [thumb_pic_ldr_add_pc]
- `0x199dad8` → `0x2a97496`: `download_revision_error` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19a8f5c`, `0x19ab854`

### `0x199fcf4..0x199fef4`

- `0x199fd18` → `0x2a9764a`: `*ProgressStatusCheckRevision` [thumb_pic_ldr_add_pc]

### `0x19a0e08..0x19a1280`

- `0x19a0ede` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]

### `0x19a3e78..0x19a4108`

- `0x19a3ea8` → `0x2a9764a`: `*ProgressStatusCheckRevision` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19a2a24`, `0x19a7118`, `0x19a74f4`, `0x19ab854`

### `0x19a4b80..0x19a59f0`

- `0x19a4bc8` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19a6158`, `0x19a7f6c`

### `0x19a5cac..0x19a5e50`

- `0x19a5d12` → `0x2a977ff`: ` but after download all objects, we recieve other revision, use old objects: ` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19a6158`

### `0x19a7b88..0x19a7e30`

- `0x19a7cde` → `0x2a97a35`: `[sqc_backend_connection::login_to_social_network] will not login, because m_static_objects_loaded: ` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19a79e0`

### `0x19a81d0..0x19a8264`

- `0x19a8200` → `0x2a979a4`: `[back-end] unable to download revision for additional static objects` [thumb16_ldr_add_pc]

### `0x19adcd8..0x19ade44`

- `0x19add5c` → `0x2a97ffb`: `[client_images_revision_checking] client_images revision is wrong:` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19ac67e`

### `0x19ade44..0x19ade84`

- `0x19ade52` → `0x2a96bf8`: `revision.xml` [thumb_pic_ldr_add_pc]

### `0x19b0f38..0x19b1014`

- `0x19b0fd6` → `0x2b7d0b0`: `N5boost3_bi6bind_tIvPFvNS_8weak_ptrIN3sqc9framework29sqc_static_objects_downloaderEEENS4_16sqc_request_typeERKSsS9_iENS0_5list5INS0_5valueIS6_EENSD_IS7_EENS_3argILi1EEENSG_ILi2EEENSD_IiEEEEEE` [thumb_pic_ldr_add_pc]

### `0x19b1550..0x19b162c`

- `0x19b15ee` → `0x2b7d170`: `N5boost3_bi6bind_tIvPFvNS_8weak_ptrIN3sqc9framework29sqc_static_objects_downloaderEEENS4_16sqc_request_typeERKSsjiENS0_5list5INS0_5valueIS6_EENSD_IS7_EENS_3argILi1EEENSG_ILi2EEENSD_IiEEEEEE` [thumb_pic_ldr_add_pc]

### `0x19b1bc8..0x19b1c98`

- `0x19b1c64` → `0x2b7d230`: `N5boost3_bi6bind_tIvPFvNS_8weak_ptrIN3sqc9framework29sqc_static_objects_downloaderEEERKSsRKSt4pairIjjEENS0_5list3INS0_5valueIS6_EENS_3argILi1EEENSI_ILi2EEEEEEE` [thumb_pic_ldr_add_pc]

### `0x19e6570..0x19e68c0`

- `0x19e674c` → `0x2a9994b`: `sqc_framework_base` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc10978`, `0xc10a30`, `0xc3d2bc`, `0x19e64b8`, `0x19fec80`, `0x1a0013c`, `0x1a0a304`

### `0x19e9228..0x19e9f44`

- `0x19e9288` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]
- `0x19e92fc` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc20258`

### `0x19ed730..0x19ed7bc`

- `0x19ed752` → `0x2a9994b`: `sqc_framework_base` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19ecabc`

### `0x19ee570..0x19efcf8`

- `0x19ee674` → `0x2a99c7f`: `framework_base::load_statics load_client_string(1)` [thumb_pic_ldr_add_pc]
- `0x19ee686` → `0x2a99c7f`: `framework_base::load_statics load_client_string(1)` [thumb_pic_ldr_add_pc]
- `0x19ee75e` → `0x2a99d1c`: `framework_base::load_statics hierarchy(2)` [thumb_pic_ldr_add_pc]
- `0x19ee770` → `0x2a99d1c`: `framework_base::load_statics hierarchy(2)` [thumb_pic_ldr_add_pc]
- `0x19ee796` → `0x2a99d69`: `framework_base::load_statics hierarchy_load(2:1)` [thumb_pic_ldr_add_pc]
- `0x19ee7a8` → `0x2a99d69`: `framework_base::load_statics hierarchy_load(2:1)` [thumb_pic_ldr_add_pc]
- `0x19ee9de` → `0x2a99dd1`: `framework_base::load_statics hierarchy_apply(2:2)` [thumb_pic_ldr_add_pc]
- `0x19ee9f0` → `0x2a99dd1`: `framework_base::load_statics hierarchy_apply(2:2)` [thumb_pic_ldr_add_pc]
- `0x19eeb58` → `0x2a99e6e`: `framework_base::load_statics load_objects_infos(3)` [thumb_pic_ldr_add_pc]
- `0x19eeb6a` → `0x2a99e6e`: `framework_base::load_statics load_objects_infos(3)` [thumb_pic_ldr_add_pc]
- `0x19eec54` → `0x2a99f2d`: `framework_base::load_statics update_from_hierarchy(4)` [thumb_pic_ldr_add_pc]
- `0x19eec66` → `0x2a99f2d`: `framework_base::load_statics update_from_hierarchy(4)` [thumb_pic_ldr_add_pc]
- `0x19eecd2` → `0x2a99f93`: `framework_base::load_statics load_restriction(5)` [thumb_pic_ldr_add_pc]
- `0x19eece4` → `0x2a99f93`: `framework_base::load_statics load_restriction(5)` [thumb_pic_ldr_add_pc]
- `0x19eed52` → `0x2a99ff9`: `framework_base::load_statics load_requests(6)` [thumb_pic_ldr_add_pc]
- `0x19eed64` → `0x2a99ff9`: `framework_base::load_statics load_requests(6)` [thumb_pic_ldr_add_pc]
- `0x19eeeea` → `0x2a9a0db`: `framework_base::load_statics load_textures(7)` [thumb_pic_ldr_add_pc]
- `0x19eeefc` → `0x2a9a0db`: `framework_base::load_statics load_textures(7)` [thumb_pic_ldr_add_pc]
- `0x19eefd4` → `0x2a9a147`: `[framework_base] load_statics: load revisions from bundle: ` [thumb_pic_ldr_add_pc]
- `0x19ef036` → `0x2a9a183`: `[framework_base] load_statics: error load revisions from bundle: ` [thumb_pic_ldr_add_pc]
- `0x19ef20e` → `0x2a9a23c`: `framework_base::load_statics allow_building_map(8)` [thumb_pic_ldr_add_pc]
- `0x19ef220` → `0x2a9a23c`: `framework_base::load_statics allow_building_map(8)` [thumb_pic_ldr_add_pc]
- `0x19ef5d4` → `0x2a9a2d1`: `framework_base::load_statics <-(leave)` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc185e0`, `0x1af2944`

### `0x19f19ac..0x19f1a48`

- `0x19f19e6` → `0x2a9a3e4`: `[ sqc_framework_base ] method set_silent_push_mode was completed unsuccessful` [thumb16_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xeb5914`

### `0x19f1b8c..0x19f1ed0`

- `0x19f1c44` → `0x2a9a12a`: `bundle_texture_revisions.xml` [thumb16_ldr_add_pc]

### `0x19f3228..0x19f575c`

- `0x19f40f2` → `0x2a9a6d7`: `load_static_objects_time` [thumb_pic_ldr_add_pc]
- `0x19f40fc` → `0x2a9a6f0`: `load_static_objects` [thumb_pic_ldr_add_pc]
- `0x19f4c0c` → `0x2a9a8fa`: `[framework_base] found in already_committed_requests: req_key= ` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0xc162a4`

### `0x19f7574..0x19f768c`

- `0x19f75ea` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]

### `0x1a00dac..0x1a00e10`

- `0x1a00dd6` → `0x2b7fc70`: `N5boost3_bi6bind_tIvNS_4_mfi3mf3IvN3sqc9framework18sqc_framework_baseERKSsS8_iEENS0_5list4INS0_5valueIPS6_EENS_3argILi1EEENSE_ILi2EEENSE_ILi3EEEEEEE` [thumb_pic_ldr_add_pc]

### `0x1a03304..0x1a03368`

- `0x1a0332e` → `0x2b80320`: `N5boost3_bi6bind_tIvNS_4_mfi3mf0IvN3sqc9framework18sqc_framework_baseEEENS0_5list1INS0_5valueIPS6_EEEEEE` [thumb_pic_ldr_add_pc]

### `0x1a3374c..0x1a3514c`

- `0x1a337bc` → `0x2a9c58c`: `read_binary_information::load_statics ->(enter)` [thumb_pic_ldr_add_pc]
- `0x1a3385c` → `0x2a9c634`: `read_binary_information::load_statics named_storage_read(1)` [thumb_pic_ldr_add_pc]
- `0x1a33b22` → `0x2a9c73f`: `read_binary_information::load_statics named_storage_clear` [thumb_pic_ldr_add_pc]
- `0x1a33b88` → `0x2a9c7b9`: `read_binary_information::load_statics script_binary_data(2)` [thumb_pic_ldr_add_pc]
- `0x1a33b9a` → `0x2a9c7b9`: `read_binary_information::load_statics script_binary_data(2)` [thumb_pic_ldr_add_pc]
- `0x1a33d02` → `0x2a9c878`: `read_binary_information::load_statics common_for_socnets(3)` [thumb_pic_ldr_add_pc]
- `0x1a33d14` → `0x2a9c878`: `read_binary_information::load_statics common_for_socnets(3)` [thumb_pic_ldr_add_pc]
- `0x1a33dd8` → `0x2a9c944`: `read_binary_information::load_statics for_socnet(4)` [thumb_pic_ldr_add_pc]
- `0x1a33dea` → `0x2a9c944`: `read_binary_information::load_statics for_socnet(4)` [thumb_pic_ldr_add_pc]
- `0x1a33f0e` → `0x2a9ca14`: `[read_binary_information] load_statics: skip read_extra_information_for_socnet ` [thumb_pic_ldr_add_pc]
- `0x1a33f70` → `0x2a9c978`: `[read_binary_information] load_statics: read_extra_information_for_socnet ` [thumb_pic_ldr_add_pc]
- `0x1a3406c` → `0x2a9c9c3`: `[read_binary_information] load_statics: error read_extra_information_for_socnet ` [thumb_pic_ldr_add_pc]
- `0x1a341ce` → `0x2a9caf6`: `read_binary_information::load_statics locale_parser(5)` [thumb_pic_ldr_add_pc]
- `0x1a342ea` → `0x2a9cb76`: `read_binary_information::load_statics provider_read_from(6)` [thumb_pic_ldr_add_pc]
- `0x1a342fc` → `0x2a9cb76`: `read_binary_information::load_statics provider_read_from(6)` [thumb_pic_ldr_add_pc]
- `0x1a3452c` → `0x2a9cc43`: `read_binary_information::load_statics excursion_black_list(7)` [thumb_pic_ldr_add_pc]
- `0x1a3453e` → `0x2a9cc43`: `read_binary_information::load_statics excursion_black_list(7)` [thumb_pic_ldr_add_pc]
- `0x1a34796` → `0x2a9cd1b`: `read_binary_information::load_statics game_defs(8)` [thumb_pic_ldr_add_pc]
- `0x1a347a8` → `0x2a9cd1b`: `read_binary_information::load_statics game_defs(8)` [thumb_pic_ldr_add_pc]
- `0x1a3494e` → `0x2a9ce11`: `read_binary_information::load_statics ->(leave)` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19ee098`

### `0x1a51ae4..0x1a51bec`

- `0x1a51b24` → `0x2a9d4c4`: `[framework_base] schedule_local_notifications schedule single notification` [thumb16_ldr_add_pc]

### `0x1a51c04..0x1a520f0`

- `0x1a51d70` → `0x2a9d50f`: `[framework_base] schedule_local_notifications is empty` [thumb16_ldr_add_pc]

### `0x1a6dda0..0x1a6e664`

- `0x1a6e006` → `0x2a9e36d`: `*NewRevisionAvailableText` [thumb_pic_ldr_add_pc]

### `0x1a6e7e0..0x1a6e874`

- `0x1a6e810` → `0x2a9e3fc`: `[sqc_backend_connection] on_revision_received_error with status: ` [thumb16_ldr_add_pc]

### `0x1cf87ec..0x1cf98c4`

- `0x1cf8be8` → `0x2aacadd`: `app_revision` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19fa3ec`

### `0x1dfae68..0x1dfb2a4`

- `0x1dfb06a` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x1dfad08`

### `0x1e15214..0x1e155e8`

- `0x1e15298` → `0x2ab1500`: `[texture] register_texture resource already registered with different revision, may be local ?` [thumb16_ldr_add_pc]

### `0x1e45c94..0x1e4612c`

- `0x1e45e78` → `0x2ab1bc5`: `[resources_manager] bad revision (0) for texture ` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x1e45bcc`, `0x1e4612c`

### `0x1e4612c..0x1e469cc`

- `0x1e46486` → `0x2ab1b6c`: `register local resource from local revisions: ` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x19ee570`, `0x1e47640`

### `0x1e49194..0x1e49220`

- `0x1e491e0` → `0x2bbcbe0`: `N5boost3_bi6bind_tIvNS_4_mfi3mf2IvN3sqc9framework21sqc_resources_managerEPNS4_13named_storing14storage_accessEPNS5_22sqc_resource_revisionsEEENS0_5list3INS0_5valueIPS6_EENS_3argILi1EEENSE_ISB_EEEEEE` [thumb_pic_ldr_add_pc]

### `0x21ae2b0..0x21ae750`

- `0x21ae34a` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x21afca8`

### `0x21af0bc..0x21af28c`

- `0x21af118` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x21af3a0`

### `0x21b19f8..0x21b1c18`

- `0x21b1a4a` → `0x2a977d3`: `revision` [thumb_pic_ldr_add_pc]
- direct callers recovered by the full Thumb scan: `0x21af92c`
