# Native binary dump: `libaCity.so`

This report is generated from the extracted APK library. It is an analysis artifact; no bytes were patched.

- Input: `analysis\apk-dump\Megapolis_4.07_22480\apk-contents\lib\armeabi-v7a\libaCity.so`
- SHA-256: `6513f1dd70fddf8614b0d484425a78c5b63170fbb27c1b14d0626732fa469310`
- Size: `47563388` bytes
- ELF: `CLASS.ELF32`, `ELF_DATA.LSB`, `ARCH.ARM`

## Scope

The dump records section layout, exported JNI entry points, offsets of strings associated with revision/static-object loading, and a bounded Thumb disassembly of the Java/native boundary. It does not claim that stripped C++ implementation names are recoverable.

## JNI boundary

- `JNI_OnLoad` at `0xbc3d3d`, size `520`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleChatJoinCompleted` at `0xc0ec09`, size `436`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleChatJoinFailed` at `0xc0edbd`, size `460`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleCommandMessageReceived` at `0xc0f13d`, size `404`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleConnectionCompleted` at `0xc0e3a5`, size `356`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleConnectionFailed` at `0xc0e62d`, size `356`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleConnectionLost` at `0xc0e791`, size `356`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleExtensionResponse` at `0xc0f2d1`, size `784`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleLoginCompleted` at `0xc0e8f5`, size `372`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleLoginFailed` at `0xc0ea69`, size `416`
- `Java_com_socialquantum_acountry_ChatClientAdapter_handleMessageReceived` at `0xc0ef89`, size `436`
- `Java_com_socialquantum_acountry_ChatClientAdapter_isLoginCompleted` at `0xc0f5e1`, size `420`
- `Java_com_socialquantum_acountry_GameMain_nativeCreate` at `0xbc411d`, size `364`
- `Java_com_socialquantum_acountry_GameMain_nativeDestroy` at `0xbc48d9`, size `692`
- `Java_com_socialquantum_acountry_GameMain_nativeDeviceInfo` at `0xbc73ed`, size `1176`
- `Java_com_socialquantum_acountry_GameMain_nativeGCMSetRegistrationId` at `0xbc9355`, size `592`
- `Java_com_socialquantum_acountry_GameMain_nativeGLRender` at `0xbc4c2d`, size `584`
- `Java_com_socialquantum_acountry_GameMain_nativeGetAdvestingKeys` at `0xbc8dbd`, size `840`
- `Java_com_socialquantum_acountry_GameMain_nativeGetPrimaryPaymentSystem` at `0xbc648d`, size `100`
- `Java_com_socialquantum_acountry_GameMain_nativeHandleUrl` at `0xbc97f9`, size `632`
- `Java_com_socialquantum_acountry_GameMain_nativeInit` at `0xbc4575`, size `588`
- `Java_com_socialquantum_acountry_GameMain_nativeIsAdvertisingServiceAvailable` at `0xbc8b65`, size `600`
- `Java_com_socialquantum_acountry_GameMain_nativeIsDisableSleep` at `0xbc5c89`, size `144`
- `Java_com_socialquantum_acountry_GameMain_nativeIsProduction` at `0xbc4841`, size `152`
- `Java_com_socialquantum_acountry_GameMain_nativeLowMemoryStorage` at `0xbc6ef1`, size `588`
- `Java_com_socialquantum_acountry_GameMain_nativeMotionAppendPoint` at `0xbc7b6d`, size `724`
- `Java_com_socialquantum_acountry_GameMain_nativeMotionDown` at `0xbc7905`, size `616`
- `Java_com_socialquantum_acountry_GameMain_nativeMotionMove` at `0xbc80dd`, size `596`
- `Java_com_socialquantum_acountry_GameMain_nativeMotionSend` at `0xbc8331`, size `816`
- `Java_com_socialquantum_acountry_GameMain_nativeMotionUp` at `0xbc7e81`, size `604`
- `Java_com_socialquantum_acountry_GameMain_nativeNeed3dRendering` at `0xbc8a21`, size `260`
- `Java_com_socialquantum_acountry_GameMain_nativeNeedOpenGLES2` at `0xbc891d`, size `260`
- `Java_com_socialquantum_acountry_GameMain_nativeOnBackPressed` at `0xbc9105`, size `592`
- `Java_com_socialquantum_acountry_GameMain_nativeOnGLDeinit` at `0xbc5369`, size `584`
- `Java_com_socialquantum_acountry_GameMain_nativeOnGLInit` at `0xbc5125`, size `580`
- `Java_com_socialquantum_acountry_GameMain_nativeOnGLResize` at `0xbc55b1`, size `592`
- `Java_com_socialquantum_acountry_GameMain_nativeOnLowMemory` at `0xbc6a5d`, size `584`
- `Java_com_socialquantum_acountry_GameMain_nativeOnPause` at `0xbc5a45`, size `580`
- `Java_com_socialquantum_acountry_GameMain_nativeOnResume` at `0xbc5d19`, size `580`
- `Java_com_socialquantum_acountry_GameMain_nativeOnStart` at `0xbc5801`, size `580`
- `Java_com_socialquantum_acountry_GameMain_nativeOnStop` at `0xbc5f5d`, size `580`
- `Java_com_socialquantum_acountry_GameMain_nativeOnTerminate` at `0xbc61a1`, size `684`
- `Java_com_socialquantum_acountry_GameMain_nativeSetLanguageCode` at `0xbc72b1`, size `316`
- `Java_com_socialquantum_acountry_GameMain_nativeSetMemoryInfo` at `0xbc64f1`, size `596`
- `Java_com_socialquantum_acountry_GameMain_nativeSetNotificationCustomData` at `0xbc713d`, size `308`
- `Java_com_socialquantum_acountry_GameMain_nativeSetPaths` at `0xbc4e75`, size `688`
- `Java_com_socialquantum_acountry_GameMain_nativeSetPlatformInfo` at `0xbc6745`, size `792`
- `Java_com_socialquantum_acountry_GameMain_nativeSetSkipTerminate` at `0xbc95a5`, size `596`
- `Java_com_socialquantum_acountry_GameMain_nativeSetTouchSlop` at `0xbc8661`, size `700`
- `Java_com_socialquantum_acountry_GameMain_nativeUpdateMemoryInfo` at `0xbc6ca5`, size `588`
- `Java_com_socialquantum_acountry_GameMain_setDeviceProxy` at `0xbc9a71`, size `624`
- `Java_com_socialquantum_acountry_HelpActivity_nativeSendSupportEmail` at `0xc0779d`, size `496`
- `Java_com_socialquantum_acountry_Logger_nativeLogDebug` at `0xbbda15`, size `156`
- `Java_com_socialquantum_acountry_Logger_nativeLogError` at `0xbbd71d`, size `156`
- `Java_com_socialquantum_acountry_Logger_nativeLogFatal` at `0xbbddf5`, size `212`
- `Java_com_socialquantum_acountry_Logger_nativeLogInfo` at `0xbbdc59`, size `156`
- `Java_com_socialquantum_acountry_Logger_nativeLogVerbose` at `0xbbdae9`, size `156`
- `Java_com_socialquantum_acountry_Logger_nativeLogWarn` at `0xbbdb85`, size `156`
- `Java_com_socialquantum_acountry_NetDownloader_onHttpRequestExecute` at `0xbbe111`, size `2`
- `Java_com_socialquantum_acountry_PlatformUI_nativeOnEditorEnterPressed` at `0xbe10c9`, size `408`
- `Java_com_socialquantum_acountry_PlatformUI_nativeOnEditorTextChange` at `0xbe0ad5`, size `504`
- `Java_com_socialquantum_acountry_PlatformUI_nativeOnHeadTrackingData` at `0xbe12a1`, size `500`
- `Java_com_socialquantum_acountry_PlatformUI_nativeOnSoftKeyboardHide` at `0xbe0ccd`, size `476`
- `Java_com_socialquantum_acountry_PlatformUI_nativeOnSoftKeyboardShown` at `0xbe0ea9`, size `480`
- `Java_com_socialquantum_acountry_PlatformUI_nativeOnVideoEnded` at `0xbe1495`, size `480`
- `Java_com_socialquantum_acountry_PlatformUI_nativeVisualLength` at `0xbe0391`, size `512`
- `Java_com_socialquantum_acountry_PlatformUI_nativeVisualTruncation` at `0xbe06b5`, size `540`
- `Java_com_socialquantum_acountry_iap_InAppPurchase_nativeOnLoadPrices` at `0xbea541`, size `1336`
- `Java_com_socialquantum_acountry_iap_InAppPurchase_nativePurchaseComplete` at `0xbe9dd5`, size `1088`
- `Java_com_socialquantum_acountry_iap_InAppPurchase_nativePurchaseError` at `0xbea379`, size `456`
- `Java_com_socialquantum_acountry_socnetapi_FacebookDelegate_nativeFBinPrefs` at `0xbff225`, size `96`
- `Java_com_socialquantum_acountry_socnetapi_FacebookDelegate_nativeRegisterExternLaunchNetworkFb` at `0xbff285`, size `236`
- `Java_com_socialquantum_acountry_socnetapi_FacebookDelegate_nativeResetLastNetwork` at `0xbff371`, size `96`
- `Java_com_socialquantum_acountry_socnetapi_NativeAuthDialog_nativeShowAuthDialog` at `0xc02f55`, size `948`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeNotifyLogout` at `0xbff141`, size `228`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnCheckUserFriendsPermissionComplete` at `0xbfdefd`, size `232`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnCheckUserFriendsPermissionError` at `0xbfdfe5`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnFriendsRequestComplete` at `0xbfdd25`, size `228`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnFriendsRequestError` at `0xbfde09`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnInviteFriendComplete` at `0xbfe95d`, size `232`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnInviteFriendError` at `0xbfec71`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnLoginRequestComplete` at `0xbfd9e1`, size `364`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnLoginRequestError` at `0xbfdb4d`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnLogoutComplete` at `0xbfd4c9`, size `228`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnLogoutError` at `0xbfd719`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnQueryRequestsComplete` at `0xbfe5a1`, size `232`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnQueryRequestsError` at `0xbfe689`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnQuerySocialLeaderboardComplete` at `0xbfef6d`, size `228`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnQuerySocialLeaderboardError` at `0xbff051`, size `240`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnQueryUserFriendsPermissionComplete` at `0xbfe0d9`, size `232`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnQueryUserFriendsPermissionError` at `0xbfe1c1`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnRequestCreated` at `0xbfe491`, size `272`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnSendAchievementComplete` at `0xbfe77d`, size `232`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnSendAchievementError` at `0xbfe865`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnSendScoreComplete` at `0xbfe959`, size `2`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnSendScoreError` at `0xbfe95b`, size `2`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnSendToWallComplete` at `0xbfe2b5`, size `232`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnSendToWallError` at `0xbfe39d`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnShowInviteFriendComplete` at `0xbfea45`, size `312`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnShowInviteFriendError` at `0xbfeb7d`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnUnregisterComplete` at `0xbfd80d`, size `228`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnUnregisterError` at `0xbfd8f1`, size `240`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnUsersProfilesRequestComplete` at `0xbfed65`, size `276`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeOnUsersProfilesRequestError` at `0xbfee79`, size `244`
- `Java_com_socialquantum_acountry_socnetapi_NetworkAdapter_nativeRefreshFriends` at `0xbfdc41`, size `228`
- `Java_com_socialquantum_acountry_support_HelpshiftSupportDelegateImpl_nativeAddMetadata` at `0xc0798d`, size `780`

## Relevant string offsets

- `0xba6f7c` / VA `0xba6f7c` (.text): `revisions2.xml`
- `0xc10b20` / VA `0xc10b20` (.text): `sqc_city_framework`
- `0xc1787c` / VA `0xc1787c` (.text): `sqc_city_framework::reload_quests`
- `0xc178ac` / VA `0xc178ac` (.text): `[city_framework] error loading tutorial`
- `0xc17b54` / VA `0xc17b54` (.text): `sqc_city_framework::on_terminate`
- `0xc18504` / VA `0xc18504` (.text): `[city_framework] failed load objects bundle`
- `0xc18544` / VA `0xc18544` (.text): `[city_framework] unable to load main.lua`
- `0xc18578` / VA `0xc18578` (.text): `[city_framework] not found main.lua`
- `0xc18a74` / VA `0xc18a74` (.text): `[city_framework] load_statics: start`
- `0xc18a9c` / VA `0xc18a9c` (.text): `city_framework::load_statics ->(enter)`
- `0xc18ac4` / VA `0xc18ac4` (.text): `city_framework::load_statics(all)`
- `0xc1ac64` / VA `0xc1ac64` (.text): `sqc_city_framework::load_request_map()`
- `0xc1eb2c` / VA `0xc1eb2c` (.text): `[sqc_city_framework] on_init() start`
- `0xc1eb98` / VA `0xc1eb98` (.text): `[sqc_city_framework::on_init] Cannot open 'city_background'`
- `0xc8ce6c` / VA `0xc8ce6c` (.text): `city_items.bin`
- `0xdf510c` / VA `0xdf510c` (.text): `city_revision_error_msg`
- `0x13b40e0` / VA `0x13b40e0` (.text): `[sqc_city_framework::load_anonses_info] failed to parse`
- `0x13ec3b0` / VA `0x13ec3b0` (.text): `sqc_city_object_info_provider::load_statics load_hierarchy`
- `0x19766dc` / VA `0x19766dc` (.text): `sqc_object_info_provider::load_statics load_hierarchy`
- `0x1993adc` / VA `0x1993adc` (.text): `[server_config] set http user agent `
- `0x1995e38` / VA `0x1995e38` (.text): `[server_config] reset ping static servers`
- `0x1995e6c` / VA `0x1995e6c` (.text): `[server_config] reset ping game servers`
- `0x19967b8` / VA `0x19967b8` (.text): `[server_config] select static server url=`
- `0x19967f4` / VA `0x19967f4` (.text): `[server_config] no static server, use first static server : `
- `0x199703c` / VA `0x199703c` (.text): `sqc_static_objects_downloader::check_revision`
- `0x199706c` / VA `0x199706c` (.text): `[objects_downloader] file is not exist for `
- `0x19970ac` / VA `0x19970ac` (.text): `[objects_downloader] check_revision: file: `
- `0x1997980` / VA `0x1997980` (.text): `[server_config] choosing game servers for network: `
- `0x19979b8` / VA `0x19979b8` (.text): `REVISION.txt`
- `0x1997c28` / VA `0x1997c28` (.text): `[back-end] revision error: xml invalid`
- `0x1997c50` / VA `0x1997c50` (.text): `revision_info`
- `0x1997c68` / VA `0x1997c68` (.text): `[back-end] revision error: root node invalid`
- `0x19993a4` / VA `0x19993a4` (.text): `[server_config] parse config for server: `
- `0x1999c64` / VA `0x1999c64` (.text): `[server_config] failed to parse yml`
- `0x199a684` / VA `0x199a684` (.text): `[objects_downloader] reset`
- `0x199a6a8` / VA `0x199a6a8` (.text): `[objects_downloader] reset on non finished tasks`
- `0x199b5f0` / VA `0x199b5f0` (.text): `[objects_downloader] download without retries`
- `0x199b62c` / VA `0x199b62c` (.text): `[objects_downloader] start download with current revision=`
- `0x199b668` / VA `0x199b668` (.text): ` and needed revision=`
- `0x199c794` / VA `0x199c794` (.text): `[objects_downloader] static objects dowloading time: `
- `0x199c7e0` / VA `0x199c7e0` (.text): `[objects_downloader] static objects dowloaded size: `
- `0x199caec` / VA `0x199caec` (.text): `[objects_downloader] remove : `
- `0x199ce50` / VA `0x199ce50` (.text): `sqc_static_objects_downloader::on_progress: got full size  `
- `0x199d040` / VA `0x199d040` (.text): `[objects_downloader] received "`
- `0x199d2e8` / VA `0x199d2e8` (.text): `[objects_downloader] unable to download `
- `0x199d314` / VA `0x199d314` (.text): `[objects_downloader] write error `
- `0x199d608` / VA `0x199d608` (.text): `[objects_downloader] all objects received. finish.`
- `0x199d644` / VA `0x199d644` (.text): `[objects_downloader] entry: `
- `0x199dba0` / VA `0x199dba0` (.text): `load_static_object_error`
- `0x19a1658` / VA `0x19a1658` (.text): `sqc_backend_connection::load_server_config_from_file() size: `
- `0x19a3328` / VA `0x19a3328` (.text): `[back-end] invalid local revision objects: `
- `0x19a34d4` / VA `0x19a34d4` (.text): `[back-end] cannot start without revision, dont use timeout`
- `0x19a40a0` / VA `0x19a40a0` (.text): `[back-end] download_revision ... `
- `0x19a40cc` / VA `0x19a40cc` (.text): `[back-end] download_revision for checking objects ... `
- `0x19a5878` / VA `0x19a5878` (.text): `min_revision`
- `0x19a5c48` / VA `0x19a5c48` (.text): `[back-end] revision_ready error: wrong version `
- `0x19a5c7c` / VA `0x19a5c7c` (.text): `[back-end] check_bundle - revision error`
- `0x19a5de8` / VA `0x19a5de8` (.text): `[back-end] requested revision : `
- `0x19a5e18` / VA `0x19a5e18` (.text): `[back-end] revision_ready error: revision invalid`
- `0x19a647c` / VA `0x19a647c` (.text): `[back-end] revision_ready error: recieved document invalid`
- `0x19a64c0` / VA `0x19a64c0` (.text): `[back-end] revision processing error, use old`
- `0x19a6704` / VA `0x19a6704` (.text): `[back-end] download revision error:`
- `0x19a672c` / VA `0x19a672c` (.text): `[back-end] download revision error for online net: `
- `0x19a6aa8` / VA `0x19a6aa8` (.text): `, use it, min_revision: `
- `0x19a6ad0` / VA `0x19a6ad0` (.text): ` but min_revision: `
- `0x19a7e10` / VA `0x19a7e10` (.text): ` and m_static_objects_done:`
- `0x19a815c` / VA `0x19a815c` (.text): `[back-end] cannot parse additional revision`
- `0x19a8190` / VA `0x19a8190` (.text): `[back-end] revision is not correct for additional static`
- `0x19e6848` / VA `0x19e6848` (.text): `server_config_name`
- `0x19e686c` / VA `0x19e686c` (.text): `server_config_name_safe`
- `0x19e9e5c` / VA `0x19e9e5c` (.text): `[sqc_framework_base] platform was changed, prev: `
- `0x19eaf20` / VA `0x19eaf20` (.text): `[framework_base] skip timer, need restart`
- `0x19ec36c` / VA `0x19ec36c` (.text): `[sqc_framework_base::on_terminate] background thread was stoped`
- `0x19ed618` / VA `0x19ed618` (.text): `[framework_base] initialize framework_base: `
- `0x19ed678` / VA `0x19ed678` (.text): `[framework_base] load http config from prefs:`
- `0x19ee01c` / VA `0x19ee01c` (.text): `[framework_base] load static_object from: `
- `0x19ee050` / VA `0x19ee050` (.text): `[framework_base] not found static object: `
- `0x19ee370` / VA `0x19ee370` (.text): `[framework_base] load objects`
- `0x19ee39c` / VA `0x19ee39c` (.text): `[framework_base] error loading read_binary_information`
- `0x19ef478` / VA `0x19ef478` (.text): `[framework_base] load_statics: start`
- `0x19ef4a0` / VA `0x19ef4a0` (.text): `framework_base::load_statics ->(enter)`
- `0x19ef4c8` / VA `0x19ef4c8` (.text): `framework_base::load_statics(all)`
- `0x19f0270` / VA `0x19f0270` (.text): `[framework_base] failed load requests`
- `0x19f0714` / VA `0x19f0714` (.text): `[framework_base] error loadin quests`
- `0x19f0744` / VA `0x19f0744` (.text): `[framework_base] restart for preventing errors`
- `0x19f0ae4` / VA `0x19f0ae4` (.text): `[framework_base] init_iap`
- `0x19f0b08` / VA `0x19f0b08` (.text): `framework_base::init_iap application not have money_barter`
- `0x19f1204` / VA `0x19f1204` (.text): `sqc_framework_base::sync_achievements`
- `0x19f132c` / VA `0x19f132c` (.text): `framework_base::parse_xml -> requests_manager`
- `0x19f1780` / VA `0x19f1780` (.text): `[framework_base] opening external bundle `
- `0x19f1e98` / VA `0x19f1e98` (.text): `[framework_base] load revisions from bundle: `
- `0x19f2d20` / VA `0x19f2d20` (.text): `[framework_base] reload_quests`
- `0x19f2d40` / VA `0x19f2d40` (.text): `framework_base::postprocess_statics reload_quests`
- `0x19f4224` / VA `0x19f4224` (.text): `[framework_base] get social requests: `
- `0x19f86f8` / VA `0x19f86f8` (.text): `[framework_base] added external bundle `
- `0x1a000d0` / VA `0x1a000d0` (.text): `[framework_base] email support from default server cfg: `
- `0x1a3458c` / VA `0x1a3458c` (.text): `[read_binary_information] load_statics: start`
- `0x1a345c0` / VA `0x1a345c0` (.text): `read_binary_information::load_statics (all)`
- `0x1a52040` / VA `0x1a52040` (.text): `[framework_base] schedule_local_notifications field got `
- `0x1a52094` / VA `0x1a52094` (.text): `[framework_base] notify '`
- `0x1a6d7a0` / VA `0x1a6d7a0` (.text): `server_revision_test`
- `0x1a6db64` / VA `0x1a6db64` (.text): `[sqc_app_resume_mgr] begin download_revision_only`
- `0x1a6e560` / VA `0x1a6e560` (.text): `[sqc_app_resume_mgr] on_revision_received_success`
- `0x1a6e594` / VA `0x1a6e594` (.text): `revision_info`
- `0x1a6e5a4` / VA `0x1a6e5a4` (.text): `revision`
- `0x1a6e5d4` / VA `0x1a6e5d4` (.text): `, server revision: `
- `0x1a6e5f4` / VA `0x1a6e5f4` (.text): `*NewRevisionAvailableTitle`
- `0x1a83288` / VA `0x1a83288` (.text): `sqc_requests_info::load_statics load`
- `0x1a832ec` / VA `0x1a832ec` (.text): `sqc_requests_info::load_statics parse yaml`
- `0x1b4e588` / VA `0x1b4e588` (.text): `sqc_quests_manager::load_statics load_data`
- `0x1b4e5b8` / VA `0x1b4e5b8` (.text): `sqc_quests_manager::load_statics parse yaml`
- `0x1b4e780` / VA `0x1b4e780` (.text): `sqc_quests_manager::load_statics load_data_postprocessing`
- `0x1b4e944` / VA `0x1b4e944` (.text): `sqc_quests_manager::load_statics load`
- `0x1df8ad0` / VA `0x1df8ad0` (.text): `[vertica] invalid revision in stored requests`
- `0x1e3e0e0` / VA `0x1e3e0e0` (.text): `revision`
- `0x1e3e834` / VA `0x1e3e834` (.text): ` revision=`
- `0x1e3e840` / VA `0x1e3e840` (.text): ` local_revision=`
- `0x1e3e854` / VA `0x1e3e854` (.text): ` revision_low=`
- `0x1e3e864` / VA `0x1e3e864` (.text): ` cached_revision=`
- `0x1e40ad0` / VA `0x1e40ad0` (.text): `revision_hi`
- `0x1e40adc` / VA `0x1e40adc` (.text): `revision_low`
- `0x1e41190` / VA `0x1e41190` (.text): `revisions.xml`
- `0x1e41c04` / VA `0x1e41c04` (.text): `<entry revision_hi='`
- `0x1e41c1c` / VA `0x1e41c1c` (.text): `' revision_low='`
- `0x1e473bc` / VA `0x1e473bc` (.text): `reset_revision`
- `0x2a4b5ee` / VA `0x2a4b5ee` (.rodata): `CPU revision`
- `0x2a4c7a7` / VA `0x2a4c7a7` (.rodata): `[city_framework] failed loading client_images_update`
- `0x2a4c7dc` / VA `0x2a4c7dc` (.rodata): `[city_framework] loading class hierarchy FAILED `
- `0x2a4c80d` / VA `0x2a4c80d` (.rodata): `[city_framework] load_statics: load earth`
- `0x2a4c837` / VA `0x2a4c837` (.rodata): `city_framework::load_statics load_earth(1)`
- `0x2a4c862` / VA `0x2a4c862` (.rodata): `[city_framework] load_statics: failed load earth with `
- `0x2a4c899` / VA `0x2a4c899` (.rodata): `[city_framework] load_statics: load options`
- `0x2a4c8c5` / VA `0x2a4c8c5` (.rodata): `city_framework::load_statics load_options(2)`
- `0x2a4c8f2` / VA `0x2a4c8f2` (.rodata): `[city_framework] load_statics: request_buff_railroad`
- `0x2a4c927` / VA `0x2a4c927` (.rodata): `city_framework::load_statics request_buff_railroad(3)`
- `0x2a4c95d` / VA `0x2a4c95d` (.rodata): `[city_framework] load_statics: load vertica`
- `0x2a4c989` / VA `0x2a4c989` (.rodata): `city_framework::load_statics load_vertica(4)`
- `0x2a4c9b6` / VA `0x2a4c9b6` (.rodata): `[city_framework] load_statics: load social_share`
- `0x2a4c9e7` / VA `0x2a4c9e7` (.rodata): `city_framework::load_statics social_share(5)`
- `0x2a4ca49` / VA `0x2a4ca49` (.rodata): `[city_framework] load_statics: can't load open graph actions`
- `0x2a4ca86` / VA `0x2a4ca86` (.rodata): `[city_framework] load_statics: release hierarhy_document`
- `0x2a4cabf` / VA `0x2a4cabf` (.rodata): `city_framework::load_statics release_hierarhy_document(6)`
- `0x2a4caf9` / VA `0x2a4caf9` (.rodata): `[city_framework] load_statics: loading class hierarchy FAILED `
- `0x2a4cb38` / VA `0x2a4cb38` (.rodata): `city_framework::load_statics ->(leave)`
- `0x2a4cb5f` / VA `0x2a4cb5f` (.rodata): `[city_framework] load_statics: done`
- `0x2a4cb83` / VA `0x2a4cb83` (.rodata): `sqc_city_framework::load_max_count_sales: failed to parse - no data`
- `0x2a4cbc7` / VA `0x2a4cbc7` (.rodata): `[sqc_city_framework::load_request_map] Error load maps: file is empty`
- `0x2a4cc0d` / VA `0x2a4cc0d` (.rodata): `[sqc_city_framework::load_request_map] Error load maps missing contract_request_map node`
- `0x2a4cc66` / VA `0x2a4cc66` (.rodata): `[sqc_city_framework::load_request_map] Error load maps missing request_factory_map node`
- `0x2a4ccbe` / VA `0x2a4ccbe` (.rodata): `[sqc_city_framework::load_request_map] Can't read energy_providing_map, node not exsist`
- `0x2a4cd16` / VA `0x2a4cd16` (.rodata): `[sqc_city_framework::load_request_map] Can't read missing water_providing_map, node not exsist`
- `0x2a4cd75` / VA `0x2a4cd75` (.rodata): `[city_framework] failed to related names - no data`
- `0x2a4cda8` / VA `0x2a4cda8` (.rodata): `/Volumes/ExtSSD/Projects/city_ru/src/test_distr/games/city/src/city/city_framework.cpp`
- `0x2a4ce3e` / VA `0x2a4ce3e` (.rodata): `[sqc_city_framework::on_init] Trying to play background music: music/music_room_0`
- `0x2a4ce90` / VA `0x2a4ce90` (.rodata): `[sqc_city_framework::on_init] Cannot open 'music/music_room_0', playing 'city_background' instead`
- `0x2a4cef2` / VA `0x2a4cef2` (.rodata): `[sqc_city_framework] on_init() end`
- `0x2a4cf29` / VA `0x2a4cf29` (.rodata): `[sqc_city_framework::process_local_notifications] custom data empty.`
- `0x2a4cf91` / VA `0x2a4cf91` (.rodata): `[ sqc_city_framework::add_downloaded_splash_bundle ] using customized splash screen is disabled`
- `0x2a4cff1` / VA `0x2a4cff1` (.rodata): `sqc_city_framework::load_quests_goals_update: failed to parse - no data`
- `0x2a4d039` / VA `0x2a4d039` (.rodata): `sqc_city_framework::load_quests_goals_update: cannot load goals_updates for `
- `0x2a4f3aa` / VA `0x2a4f3aa` (.rodata): `[sqc_city_framework::bind_script_objects] not found city_scriptable_buildingsite.lua`
- `0x2a4f3ff` / VA `0x2a4f3ff` (.rodata): `[city_framework::bind_script_objects] unable to load city_scriptable_buildingsite.lua`
- `0x2a4f51c` / VA `0x2a4f51c` (.rodata): `[sqc_city_framework::bind_script_objects] not found scriptable_game_objects_factory.lua`
- `0x2a4f574` / VA `0x2a4f574` (.rodata): `[city_framework::bind_script_objects] unable to load scriptable_game_objects_factory.lua`
- `0x2a4f5cd` / VA `0x2a4f5cd` (.rodata): `[sqc_framework_base] `
- `0x2a50648` / VA `0x2a50648` (.rodata): `city_items.yml`
- `0x2a5a0c8` / VA `0x2a5a0c8` (.rodata): `city_revision_error_msg.yaml`
- `0x2a5a0e5` / VA `0x2a5a0e5` (.rodata): `city_revision_error_msg`
- `0x2a7ce78` / VA `0x2a7ce78` (.rodata): `[sqc_city_framework::load_anonses_info] can't find 'anonses' attribute`
- `0x2a8809f` / VA `0x2a8809f` (.rodata): `sqc_city_framework::railroad_events_info::load: cannot get root node`
- `0x2a880e4` / VA `0x2a880e4` (.rodata): `sqc_city_framework::railroad_events_info::load: cannot get node `
- `0x2a95f10` / VA `0x2a95f10` (.rodata): `sqc_object_info_provider::load_statics load_hierarchy parse yaml(1)`
- `0x2a95fc1` / VA `0x2a95fc1` (.rodata): `sqc_object_info_provider::load_statics load_hierarchy class_factory(2)`
- `0x2a96008` / VA `0x2a96008` (.rodata): `sqc_object_info_provider::load_statics load_hierarchy drawing_provider(3)`
- `0x2a96052` / VA `0x2a96052` (.rodata): `sqc_object_info_provider::load_statics load_hierarchy version_provider(4)`
- `0x2a96bf8` / VA `0x2a96bf8` (.rodata): `revision.xml`
- `0x2a96c0d` / VA `0x2a96c0d` (.rodata): `[server_config] no static server, use default static server : `
- `0x2a96c4c` / VA `0x2a96c4c` (.rodata): `[server_config] select game server url=`
- `0x2a96c74` / VA `0x2a96c74` (.rodata): `[server_config] first game server url=`
- `0x2a96c9b` / VA `0x2a96c9b` (.rodata): `[server_config] yml is empty`
- `0x2a96d8b` / VA `0x2a96d8b` (.rodata): `[server_config] found server features for `
- `0x2a96e5d` / VA `0x2a96e5d` (.rodata): `[server_config] using static server from settings: `
- `0x2a96f02` / VA `0x2a96f02` (.rodata): `[server_config] no server entry is found for: `
- `0x2a96f31` / VA `0x2a96f31` (.rodata): `[server_config] no static_server entry is found for: `
- `0x2a96fab` / VA `0x2a96fab` (.rodata): `revisions`
- `0x2a96fe3` / VA `0x2a96fe3` (.rodata): `[server_config] no revision node`
- `0x2a9701d` / VA `0x2a9701d` (.rodata): `[server_config] error parsing yaml!`
- `0x2a97047` / VA `0x2a97047` (.rodata): `[objects_downloader] use random in files url`
- `0x2a9707b` / VA `0x2a9707b` (.rodata): `[objects_downloader] have no size info for: `
- `0x2a970a8` / VA `0x2a970a8` (.rodata): `[objects_downloader] start task `
- `0x2a970d9` / VA `0x2a970d9` (.rodata): `[objects_downloader] `
- `0x2a97125` / VA `0x2a97125` (.rodata): `[objects_downloader] new files' download queuing has been finished`
- `0x2a97168` / VA `0x2a97168` (.rodata): `[objects_downloader] check_revision empty for path `
- `0x2a9719c` / VA `0x2a9719c` (.rodata): `[objects_downloader] check_revision: empty path for: `
- `0x2a971d2` / VA `0x2a971d2` (.rodata): `[objects_downloader] check_revision: file is not exist: `
- `0x2a9721e` / VA `0x2a9721e` (.rodata): `[objects_downloader] crc error for `
- `0x2a97242` / VA `0x2a97242` (.rodata): `[objects_downloader] file size error for `
- `0x2a9726c` / VA `0x2a9726c` (.rodata): `[objects_downloader] check_revision: wrong file size: `
- `0x2a972af` / VA `0x2a972af` (.rodata): `[objects_downloader] skip check_revision for file (no checksum entry found): `
- `0x2a972fd` / VA `0x2a972fd` (.rodata): `[objects_downloader] check_static_objects_exist_in_bundle not found `
- `0x2a97342` / VA `0x2a97342` (.rodata): `[objects_downloader] check_static_objects_exist_in_bundle: all files exists`
- `0x2a9738e` / VA `0x2a9738e` (.rodata): `[objects_downloader] error: unable to receive all objects.`
- `0x2a973c9` / VA `0x2a973c9` (.rodata): `[objects_downloader] error without retries`
- `0x2a973f4` / VA `0x2a973f4` (.rodata): `[objects_downloader] cancel`
- `0x2a97410` / VA `0x2a97410` (.rodata): `[objects_downloader] retry `
- `0x2a9742c` / VA `0x2a9742c` (.rodata): `server_config_error`
- `0x2a97454` / VA `0x2a97454` (.rodata): `download_static_object_error`
- `0x2a97496` / VA `0x2a97496` (.rodata): `download_revision_error`
- `0x2a974ae` / VA `0x2a974ae` (.rodata): `game_revision_error`
- `0x2a9764a` / VA `0x2a9764a` (.rodata): `*ProgressStatusCheckRevision`
- `0x2a977d3` / VA `0x2a977d3` (.rodata): `revision`
- `0x2a977dc` / VA `0x2a977dc` (.rodata): `[back-end] printing revision file:`
- `0x2a977ff` / VA `0x2a977ff` (.rodata): ` but after download all objects, we recieve other revision, use old objects: `
- `0x2a97881` / VA `0x2a97881` (.rodata): `[back-end] on_download_static_objects_error found prev_revision : `
- `0x2a978c4` / VA `0x2a978c4` (.rodata): `[back-end] on_download_static_objects_error found prev revision: `
- `0x2a97960` / VA `0x2a97960` (.rodata): `[back-end] complete download revision for additional static objects`
- `0x2a979a4` / VA `0x2a979a4` (.rodata): `[back-end] unable to download revision for additional static objects`
- `0x2a97a35` / VA `0x2a97a35` (.rodata): `[sqc_backend_connection::login_to_social_network] will not login, because m_static_objects_loaded: `
- `0x2a97ffb` / VA `0x2a97ffb` (.rodata): `[client_images_revision_checking] client_images revision is wrong:`
- `0x2a9805d` / VA `0x2a9805d` (.rodata): `backend_download_static_objects_complete_event`
- `0x2a9814b` / VA `0x2a9814b` (.rodata): `server_config_provider_id`
- `0x2a98165` / VA `0x2a98165` (.rodata): `server_config_game_server_ready_event`
- `0x2a9818b` / VA `0x2a9818b` (.rodata): `server_config_no_game_servers_event`
- `0x2a981af` / VA `0x2a981af` (.rodata): `remote_static_objects_id`
- `0x2a981c8` / VA `0x2a981c8` (.rodata): `remote_static_objects_news_downloaded_event`
- `0x2a981f4` / VA `0x2a981f4` (.rodata): `remote_static_objects_client_ui_downloaded_event`
- `0x2a98225` / VA `0x2a98225` (.rodata): `remote_static_objects_external_bundles_downloaded_event`
- `0x2a98297` / VA `0x2a98297` (.rodata): `[back-end] parse_revision min_build: applying '`
- `0x2a982dc` / VA `0x2a982dc` (.rodata): `[back-end] parse_revision min_build set to: `
- `0x2a98309` / VA `0x2a98309` (.rodata): `[back-end] parse_revision min_build: could not find '`
- `0x2a9994b` / VA `0x2a9994b` (.rodata): `sqc_framework_base`
- `0x2a99991` / VA `0x2a99991` (.rodata): `[sqc_framework_base] TA start server port: `
- `0x2a999bd` / VA `0x2a999bd` (.rodata): `[sqc_framework_base] TA server is disabled`
- `0x2a99a00` / VA `0x2a99a00` (.rodata): `[sqc_framework_base] TA create widget inspector`
- `0x2a99a30` / VA `0x2a99a30` (.rodata): `[sqc_framework_base] TA widget inspector is disabled`
- `0x2a99a6b` / VA `0x2a99a6b` (.rodata): `[sqc_framework_base] set errors_level to `
- `0x2a99ae6` / VA `0x2a99ae6` (.rodata): `[sqc_framework_base::on_terminate] wait for background thread...`
- `0x2a99bd6` / VA `0x2a99bd6` (.rodata): `[framework_base] load static_object from bundle : `
- `0x2a99c09` / VA `0x2a99c09` (.rodata): `[framework_base] error load static_object from bundle. File name: `
- `0x2a99c4c` / VA `0x2a99c4c` (.rodata): `[framework_base] load_statics: load client strings`
- `0x2a99c7f` / VA `0x2a99c7f` (.rodata): `framework_base::load_statics load_client_string(1)`
- `0x2a99cb2` / VA `0x2a99cb2` (.rodata): `[framework_base] load_statics: error loading client strings`
- `0x2a99cee` / VA `0x2a99cee` (.rodata): `[framework_base] load_statics: load hierarchy`
- `0x2a99d1c` / VA `0x2a99d1c` (.rodata): `framework_base::load_statics hierarchy(2)`
- `0x2a99d69` / VA `0x2a99d69` (.rodata): `framework_base::load_statics hierarchy_load(2:1)`
- `0x2a99d9a` / VA `0x2a99d9a` (.rodata): `[framework_base] load_statics: error loading hierarchy`
- `0x2a99dd1` / VA `0x2a99dd1` (.rodata): `framework_base::load_statics hierarchy_apply(2:2)`
- `0x2a99e03` / VA `0x2a99e03` (.rodata): `[framework_base] load_statics: error on_hierarchy_loaded`
- `0x2a99e3c` / VA `0x2a99e3c` (.rodata): `[framework_base] load_statics: load objects_infos`
- `0x2a99e6e` / VA `0x2a99e6e` (.rodata): `framework_base::load_statics load_objects_infos(3)`
- `0x2a99ec0` / VA `0x2a99ec0` (.rodata): `[framework_base] load_statics: error load_objects_infos`
- `0x2a99ef8` / VA `0x2a99ef8` (.rodata): `[framework_base] load_statics: update from hierarchy`
- `0x2a99f2d` / VA `0x2a99f2d` (.rodata): `framework_base::load_statics update_from_hierarchy(4)`
- `0x2a99f63` / VA `0x2a99f63` (.rodata): `[framework_base] load_statics: load restriction`
- `0x2a99f93` / VA `0x2a99f93` (.rodata): `framework_base::load_statics load_restriction(5)`
- `0x2a99fc4` / VA `0x2a99fc4` (.rodata): `[framework_base] load_statics: load requests_manager`
- `0x2a99ff9` / VA `0x2a99ff9` (.rodata): `framework_base::load_statics load_requests(6)`
- `0x2a9a027` / VA `0x2a9a027` (.rodata): `[framework_base] load_statics: failed load requests_manager`
- `0x2a9a063` / VA `0x2a9a063` (.rodata): `[framework_base] load_statics: configure downloader set url: "`
- `0x2a9a0a2` / VA `0x2a9a0a2` (.rodata): `[framework_base] load_statics: load texture descriptions`
- `0x2a9a0db` / VA `0x2a9a0db` (.rodata): `framework_base::load_statics load_textures(7)`
- `0x2a9a12a` / VA `0x2a9a12a` (.rodata): `bundle_texture_revisions.xml`
- `0x2a9a147` / VA `0x2a9a147` (.rodata): `[framework_base] load_statics: load revisions from bundle: `
- `0x2a9a183` / VA `0x2a9a183` (.rodata): `[framework_base] load_statics: error load revisions from bundle: `
- `0x2a9a1c5` / VA `0x2a9a1c5` (.rodata): `[framework_base] load_statics: error load resources_description`
- `0x2a9a205` / VA `0x2a9a205` (.rodata): `[framework_base] load_statics: load allow building map`
- `0x2a9a23c` / VA `0x2a9a23c` (.rodata): `framework_base::load_statics allow_building_map(8)`
- `0x2a9a2a4` / VA `0x2a9a2a4` (.rodata): `[framework_base] load_statics: failed load  `
- `0x2a9a2d1` / VA `0x2a9a2d1` (.rodata): `framework_base::load_statics <-(leave)`
- `0x2a9a2f8` / VA `0x2a9a2f8` (.rodata): `[framework_base] load_statics: done`
- `0x2a9a373` / VA `0x2a9a373` (.rodata): `framework_base::parse_server_response -> game_parse_server_response`
- `0x2a9a3e4` / VA `0x2a9a3e4` (.rodata): `[ sqc_framework_base ] method set_silent_push_mode was completed unsuccessful`
- `0x2a9a6d7` / VA `0x2a9a6d7` (.rodata): `load_static_objects_time`
- `0x2a9a6f0` / VA `0x2a9a6f0` (.rodata): `load_static_objects`
- `0x2a9a704` / VA `0x2a9a704` (.rodata): `[framework_base] fire configuration ready event`
- `0x2a9a734` / VA `0x2a9a734` (.rodata): `[framework_base] loggin_complete, reset is_first xml`
- `0x2a9a775` / VA `0x2a9a775` (.rodata): `[framework_base] load http config from server config:`
- `0x2a9a7ab` / VA `0x2a9a7ab` (.rodata): `[framework_base] init statistics: `
- `0x2a9a7e3` / VA `0x2a9a7e3` (.rodata): `[framework_base] static download size=`
- `0x2a9a814` / VA `0x2a9a814` (.rodata): `[framework_base] platform store available: `
- `0x2a9a855` / VA `0x2a9a855` (.rodata): `[framework_base] purchase transaction version: `
- `0x2a9a885` / VA `0x2a9a885` (.rodata): `[framework_base] email support: `
- `0x2a9a8c0` / VA `0x2a9a8c0` (.rodata): `[framework_base] change_network_begin, reset is_first xml`
- `0x2a9a8fa` / VA `0x2a9a8fa` (.rodata): `[framework_base] found in already_committed_requests: req_key= `
- `0x2a9aa66` / VA `0x2a9aa66` (.rodata): `/Volumes/ExtSSD/Projects/city_ru/src/test_distr/shared/sqc_country/src/country_base/sqc_framework_base.cpp`
- `0x2a9b0b8` / VA `0x2a9b0b8` (.rodata): `unpack_loaded_bundles_with_revisions`
- `0x2a9c58c` / VA `0x2a9c58c` (.rodata): `read_binary_information::load_statics ->(enter)`
- `0x2a9c5bc` / VA `0x2a9c5bc` (.rodata): `[read_binary_information] load_statics: invalid input stream`
- `0x2a9c5f9` / VA `0x2a9c5f9` (.rodata): `[read_binary_information] load_statics: read named_storage`
- `0x2a9c634` / VA `0x2a9c634` (.rodata): `read_binary_information::load_statics named_storage_read(1)`
- `0x2a9c670` / VA `0x2a9c670` (.rodata): `[read_binary_information] load_statics: cannot load storage with requested version `
- `0x2a9c6c4` / VA `0x2a9c6c4` (.rodata): `[read_binary_information] load_statics: named_storage dump: `
- `0x2a9c701` / VA `0x2a9c701` (.rodata): `[read_binary_information] load_statics: cannot init repacker `
- `0x2a9c73f` / VA `0x2a9c73f` (.rodata): `read_binary_information::load_statics named_storage_clear`
- `0x2a9c779` / VA `0x2a9c779` (.rodata): `[read_binary_information] load_statics: read script_binary_data`
- `0x2a9c7b9` / VA `0x2a9c7b9` (.rodata): `read_binary_information::load_statics script_binary_data(2)`
- `0x2a9c7f5` / VA `0x2a9c7f5` (.rodata): `[read_binary_information] load_statics: loading script data failed`
- `0x2a9c838` / VA `0x2a9c838` (.rodata): `[read_binary_information] load_statics: read common_for_socnets`
- `0x2a9c878` / VA `0x2a9c878` (.rodata): `read_binary_information::load_statics common_for_socnets(3)`
- `0x2a9c8b4` / VA `0x2a9c8b4` (.rodata): `[read_binary_information] load_statics: read_extra_information_common_for_socnets error`
- `0x2a9c90c` / VA `0x2a9c90c` (.rodata): `[read_binary_information] load_statics: read for_socnet`
- `0x2a9c944` / VA `0x2a9c944` (.rodata): `read_binary_information::load_statics for_socnet(4)`
- `0x2a9c978` / VA `0x2a9c978` (.rodata): `[read_binary_information] load_statics: read_extra_information_for_socnet `
- `0x2a9c9c3` / VA `0x2a9c9c3` (.rodata): `[read_binary_information] load_statics: error read_extra_information_for_socnet `
- `0x2a9ca14` / VA `0x2a9ca14` (.rodata): `[read_binary_information] load_statics: skip read_extra_information_for_socnet `
- `0x2a9ca64` / VA `0x2a9ca64` (.rodata): `[read_binary_information] load_statics: not found store_id_extra_data_section section`
- `0x2a9caba` / VA `0x2a9caba` (.rodata): `[read_binary_information] load_statics: apply locale_parser`
- `0x2a9caf6` / VA `0x2a9caf6` (.rodata): `read_binary_information::load_statics locale_parser(5)`
- `0x2a9cb2d` / VA `0x2a9cb2d` (.rodata): `[read_binary_information] load_statics: read object_information_provider`
- `0x2a9cb76` / VA `0x2a9cb76` (.rodata): `read_binary_information::load_statics provider_read_from(6)`
- `0x2a9cbb2` / VA `0x2a9cbb2` (.rodata): `[read_binary_information] load_statics: object_information_provider read error`
- `0x2a9cc01` / VA `0x2a9cc01` (.rodata): `[read_binary_information] load_statics: read excursion_black_list`
- `0x2a9cc43` / VA `0x2a9cc43` (.rodata): `read_binary_information::load_statics excursion_black_list(7)`
- `0x2a9cc81` / VA `0x2a9cc81` (.rodata): `[read_binary_information] load_statics: not found store_id_extra_data_excursion_black_list section`
- `0x2a9cce4` / VA `0x2a9cce4` (.rodata): `[read_binary_information] load_statics: read game_defs`
- `0x2a9cd1b` / VA `0x2a9cd1b` (.rodata): `read_binary_information::load_statics game_defs(8)`
- `0x2a9cd4e` / VA `0x2a9cd4e` (.rodata): `[read_binary_information] load_statics: game defs: `
- `0x2a9cd82` / VA `0x2a9cd82` (.rodata): `[read_binary_information] load_statics: error parsing defs:`
- `0x2a9cdbe` / VA `0x2a9cdbe` (.rodata): `[read_binary_information] load_statics: not found store_id_game_defs_entry section`
- `0x2a9ce11` / VA `0x2a9ce11` (.rodata): `read_binary_information::load_statics ->(leave)`
- `0x2a9ce41` / VA `0x2a9ce41` (.rodata): `[read_binary_information] load_statics: done`
- `0x2a9d4c4` / VA `0x2a9d4c4` (.rodata): `[framework_base] schedule_local_notifications schedule single notification`
- `0x2a9d50f` / VA `0x2a9d50f` (.rodata): `[framework_base] schedule_local_notifications is empty`
- `0x2a9e236` / VA `0x2a9e236` (.rodata): `[sqc_app_resume_mgr] on_revision_received_success, received revision: `
- `0x2a9e27d` / VA `0x2a9e27d` (.rodata): `[sqc_app_resume_mgr] on_revision_received_success, get_revision_xml_doc failed`
- `0x2a9e2cc` / VA `0x2a9e2cc` (.rodata): `[sqc_app_resume_mgr] on_get_revision_complete, current revision: `
- `0x2a9e30e` / VA `0x2a9e30e` (.rodata): `[sqc_app_resume_mgr] on_get_revision_complete, current revision is less than a server revision`
- `0x2a9e36d` / VA `0x2a9e36d` (.rodata): `*NewRevisionAvailableText`
- `0x2a9e3ad` / VA `0x2a9e3ad` (.rodata): `[sqc_app_resume_mgr] on_get_revision_complete, can't retrive server revision: `
- `0x2a9e3fc` / VA `0x2a9e3fc` (.rodata): `[sqc_backend_connection] on_revision_received_error with status: `
- `0x2aacadd` / VA `0x2aacadd` (.rodata): `app_revision`
- `0x2ab1500` / VA `0x2ab1500` (.rodata): `[texture] register_texture resource already registered with different revision, may be local ?`
- `0x2ab1880` / VA `0x2ab1880` (.rodata): `revision_low`
- `0x2ab18f6` / VA `0x2ab18f6` (.rodata): `revision_crc`
- `0x2ab1b6c` / VA `0x2ab1b6c` (.rodata): `register local resource from local revisions: `
- `0x2ab1bc5` / VA `0x2ab1bc5` (.rodata): `[resources_manager] bad revision (0) for texture `
- `0x2aba1c8` / VA `0x2aba1c8` (.rodata): `Warning: unknown JFIF revision number %d.%02d`
- `0x2addd30` / VA `0x2addd30` (.rodata): `N5boost6detail17sp_counted_impl_pIN3sqc4city18sqc_city_frameworkEEE`
- `0x2addd80` / VA `0x2addd80` (.rodata): `N5boost3_bi6bind_tINS_10shared_ptrIN3sqc15sqc_data_streamEEENS_4_mfi3mf1IS5_NS3_9framework13sqc_frameworkERKSsEENS0_5list2INS0_5valueIPNS3_4city18sqc_city_frameworkEEENS_3argILi1EEEEEEE`
- `0x2ae0510` / VA `0x2ae0510` (.rodata): `N3sqc4city18sqc_city_frameworkE`
- `0x2ae0820` / VA `0x2ae0820` (.rodata): `N4sstl21sstl_type_info_helperIN3sqc4city18sqc_city_frameworkENS1_9framework18sqc_framework_baseEEE`
- `0x2ae0890` / VA `0x2ae0890` (.rodata): `N4sstl26sstl_type_info_helper_baseIN3sqc4city18sqc_city_frameworkELb0EEE`
- `0x2ae08e0` / VA `0x2ae08e0` (.rodata): `N4sstl33sstl_type_info_helper_common_baseIN3sqc4city18sqc_city_frameworkEEE`
- `0x2ae0960` / VA `0x2ae0960` (.rodata): `N4sstl26sstl_type_info_helper_baseIN3sqc4city18sqc_city_frameworkELb0EE20shared_object_helperE`
- `0x2ae6c50` / VA `0x2ae6c50` (.rodata): `N3sqc4city22sqc_city_server_configE`
- `0x2ae8e20` / VA `0x2ae8e20` (.rodata): `N3sqc9framework24sqc_single_file_resourceINS0_12sqc_resourceEE27downloading_task_revisionedE`
- `0x2ae8e80` / VA `0x2ae8e80` (.rodata): `N5boost6detail17sp_counted_impl_pIN3sqc9framework24sqc_single_file_resourceINS3_12sqc_resourceEE27downloading_task_revisionedEEE`
- `0x2af77a0` / VA `0x2af77a0` (.rodata): `N3sqc9framework23city_revision_error_msgE`
- `0x2af7c00` / VA `0x2af7c00` (.rodata): `N5boost6detail17sp_counted_impl_pIN3sqc9framework23city_revision_error_msgEEE`
- `0x2af7cf0` / VA `0x2af7cf0` (.rodata): `N5boost3_bi6bind_tIvNS_4_mfi3mf0IvN3sqc9framework23city_revision_error_msgEEENS0_5list1INS0_5valueIPS6_EEEEEE`
- `0x2b293a0` / VA `0x2b293a0` (.rodata): `N3sqc4info26city_items_activity_configE`
- `0x2b3c690` / VA `0x2b3c690` (.rodata): `N5boost6detail17sp_counted_impl_pIN3sqc4info26city_items_activity_configEEE`
- `0x2b3e170` / VA `0x2b3e170` (.rodata): `N5boost3_bi6bind_tIxNS_4_mfi4cmf1IxN3sqc4info26city_items_activity_configESsEENS0_5list2INS0_5valueIPKS6_EENS9_ISsEEEEEE`
- `0x2b7cec0` / VA `0x2b7cec0` (.rodata): `N3sqc9framework22sqc_server_config_baseE`
- `0x2b7cef0` / VA `0x2b7cef0` (.rodata): `N3sqc9framework29sqc_static_objects_downloaderE`
- `0x2b7cf50` / VA `0x2b7cf50` (.rodata): `N3sqc9framework17sqc_server_configE`
- `0x2b7cfb0` / VA `0x2b7cfb0` (.rodata): `N5boost23enable_shared_from_thisIN3sqc9framework29sqc_static_objects_downloaderEEE`
- `0x2b7d0b0` / VA `0x2b7d0b0` (.rodata): `N5boost3_bi6bind_tIvPFvNS_8weak_ptrIN3sqc9framework29sqc_static_objects_downloaderEEENS4_16sqc_request_typeERKSsS9_iENS0_5list5INS0_5valueIS6_EENSD_IS7_EENS_3argILi1EEENSG_ILi2EEENSD_IiEEEEEE`
- `0x2b7d170` / VA `0x2b7d170` (.rodata): `N5boost3_bi6bind_tIvPFvNS_8weak_ptrIN3sqc9framework29sqc_static_objects_downloaderEEENS4_16sqc_request_typeERKSsjiENS0_5list5INS0_5valueIS6_EENSD_IS7_EENS_3argILi1EEENSG_ILi2EEENSD_IiEEEEEE`
- `0x2b7d230` / VA `0x2b7d230` (.rodata): `N5boost3_bi6bind_tIvPFvNS_8weak_ptrIN3sqc9framework29sqc_static_objects_downloaderEEERKSsRKSt4pairIjjEENS0_5list3INS0_5valueIS6_EENS_3argILi1EEENSI_ILi2EEEEEEE`
- `0x2b7d470` / VA `0x2b7d470` (.rodata): `N5boost6detail17sp_counted_impl_pIN3sqc9framework29sqc_static_objects_downloaderEEE`
- `0x2b7f850` / VA `0x2b7f850` (.rodata): `N3sqc9framework18sqc_framework_baseE`
- `0x2b7f970` / VA `0x2b7f970` (.rodata): `N4sstl21sstl_type_info_helperIN3sqc9framework18sqc_framework_baseENS2_13sqc_frameworkEEE`
- `0x2b7f9d0` / VA `0x2b7f9d0` (.rodata): `N4sstl26sstl_type_info_helper_baseIN3sqc9framework18sqc_framework_baseELb0EEE`
- `0x2b7fa20` / VA `0x2b7fa20` (.rodata): `N4sstl33sstl_type_info_helper_common_baseIN3sqc9framework18sqc_framework_baseEEE`
- `0x2b7fa80` / VA `0x2b7fa80` (.rodata): `N4sstl26sstl_type_info_helper_baseIN3sqc9framework18sqc_framework_baseELb0EE20shared_object_helperE`
- `0x2b7fc70` / VA `0x2b7fc70` (.rodata): `N5boost3_bi6bind_tIvNS_4_mfi3mf3IvN3sqc9framework18sqc_framework_baseERKSsS8_iEENS0_5list4INS0_5valueIPS6_EENS_3argILi1EEENSE_ILi2EEENSE_ILi3EEEEEEE`
- `0x2b802d0` / VA `0x2b802d0` (.rodata): `7sqc_logILN4sstl14sstl_log_levelE5EN3sqc9framework18sqc_framework_baseELb1EE`
- `0x2b80320` / VA `0x2b80320` (.rodata): `N5boost3_bi6bind_tIvNS_4_mfi3mf0IvN3sqc9framework18sqc_framework_baseEEENS0_5list1INS0_5valueIPS6_EEEEEE`
- `0x2bbcbe0` / VA `0x2bbcbe0` (.rodata): `N5boost3_bi6bind_tIvNS_4_mfi3mf2IvN3sqc9framework21sqc_resources_managerEPNS4_13named_storing14storage_accessEPNS5_22sqc_resource_revisionsEEENS0_5list3INS0_5valueIPS6_EENS_3argILi1EEENSE_ISB_EEEEEE`
- `0x2bc0250` / VA `0x2bc0250` (.rodata): `N3sqc9framework24sqc_single_file_resourceINS0_8texture220sqc_texture_resourceEE27downloading_task_revisionedE`
- `0x2bc02c0` / VA `0x2bc02c0` (.rodata): `N5boost6detail17sp_counted_impl_pIN3sqc9framework24sqc_single_file_resourceINS3_8texture220sqc_texture_resourceEE27downloading_task_revisionedEEE`

## JNI Thumb disassembly

### `JNI_OnLoad`

```text
0x00bc3d3c: push {r4, r5, r6, r7, lr}
0x00bc3d3e: add r7, sp, #0xc
0x00bc3d40: str r8, [sp, #-0x4]!
0x00bc3d44: sub sp, #0x1a8
0x00bc3d46: ldr r0, [pc, #0x194]
0x00bc3d48: movs r1, #1
0x00bc3d4a: add r0, pc
0x00bc3d4c: ldr r0, [r0]
0x00bc3d4e: ldr r0, [r0]
0x00bc3d50: str r0, [sp, #0x1a4]
0x00bc3d52: movw r0, #0x8080
0x00bc3d56: blx #0x280cf0
0x00bc3d5a: ldr r1, [pc, #0x184]
0x00bc3d5c: add r1, pc
0x00bc3d5e: str r0, [r1]
0x00bc3d60: movw r1, #0x8080
0x00bc3d64: blx #0x280c78
0x00bc3d68: mov.w r0, #0x800
0x00bc3d6c: mov.w r4, #0x800
0x00bc3d70: blx #0x280cfc
0x00bc3d74: ldr r1, [pc, #0x16c]
0x00bc3d76: mov.w r8, #0
0x00bc3d7a: str r4, [sp, #0x18]
0x00bc3d7c: add r1, pc
0x00bc3d7e: str r0, [sp, #0x10]
0x00bc3d80: str.w r8, [sp, #0x14]
0x00bc3d84: str r0, [r1]
0x00bc3d86: add r0, sp, #0x10
0x00bc3d88: movs r1, #0
0x00bc3d8a: blx #0x280d08
0x00bc3d8e: ldr r4, [pc, #0x158]
0x00bc3d90: mov r5, r0
0x00bc3d92: mov.w r1, #0x410
0x00bc3d96: str.w r8, [sp, #0xc]
0x00bc3d9a: add r4, pc
0x00bc3d9c: strd r8, r8, [sp, #4]
0x00bc3da0: mov r0, r4
0x00bc3da2: blx #0x280ccc
0x00bc3da6: ldr r0, [pc, #0x144]
0x00bc3da8: movs r1, #4
0x00bc3daa: movt r1, #0x8000
0x00bc3dae: cmp r5, #0
0x00bc3db0: it eq
0x00bc3db2: addeq.w r1, r1, #0x8000000
0x00bc3db6: add r0, pc
0x00bc3db8: add.w r2, r4, #0x40
0x00bc3dbc: mov r5, sp
0x00bc3dbe: str r1, [sp, #8]
0x00bc3dc0: mov r1, r5
0x00bc3dc2: str r0, [sp]
0x00bc3dc4: movs r0, #4
0x00bc3dc6: blx #0x280d14
0x00bc3dca: add.w r2, r4, #0x60
0x00bc3dce: movs r0, #6
0x00bc3dd0: mov r1, r5
0x00bc3dd2: blx #0x280d14
0x00bc3dd6: add.w r2, r4, #0x70
0x00bc3dda: movs r0, #7
0x00bc3ddc: mov r1, r5
0x00bc3dde: blx #0x280d14
0x00bc3de2: add.w r2, r4, #0x80
0x00bc3de6: movs r0, #8
0x00bc3de8: mov r1, r5
0x00bc3dea: blx #0x280d14
0x00bc3dee: add.w r2, r4, #0xb0
0x00bc3df2: movs r0, #0xb
0x00bc3df4: mov r1, r5
0x00bc3df6: blx #0x280d14
0x00bc3dfa: add.w r2, r4, #0x100
0x00bc3dfe: movs r0, #0x10
0x00bc3e00: mov r1, r5
0x00bc3e02: blx #0x280d14
0x00bc3e06: ldr r0, [pc, #0xe8]
0x00bc3e08: add r4, sp, #0xe0
0x00bc3e0a: movs r5, #5
0x00bc3e0c: movs r1, #0x10
0x00bc3e0e: add r0, pc
0x00bc3e10: adds r0, #8
0x00bc3e12: str r0, [sp, #0xe0]
0x00bc3e14: add.w r0, r4, #8
0x00bc3e18: str r5, [sp, #0xe4]
0x00bc3e1a: blx #0xe659a0
0x00bc3e1e: ldr r0, [pc, #0xd4]
0x00bc3e20: adr r6, #0xd4
0x00bc3e22: str r6, [sp, #0x1a0]
0x00bc3e24: add r0, pc
0x00bc3e26: strb.w r8, [sp, #0x19c]
0x00bc3e2a: adds r0, #8
0x00bc3e2c: str r0, [sp, #0xe0]
0x00bc3e2e: adr r1, #0xcc
0x00bc3e30: mov r0, r4
0x00bc3e32: bl #0xbc3f44
0x00bc3e36: add r0, sp, #0xe0
0x00bc3e38: bl #0xbbdd2c
0x00bc3e3c: bl #0xbc34c4
0x00bc3e40: mov r4, r0
0x00bc3e42: ldr r0, [pc, #0xd0]
0x00bc3e44: ldr r1, [pc, #0xd0]
0x00bc3e46: add r0, pc
0x00bc3e48: add r1, pc
0x00bc3e4a: str r4, [r0]
0x00bc3e4c: add.w r0, r1, #8
0x00bc3e50: strd r0, r5, [sp, #0x1c]
0x00bc3e54: add r5, sp, #0x1c
0x00bc3e56: add.w r0, r5, #8
0x00bc3e5a: movs r1, #0x10
0x00bc3e5c: blx #0xe659a0
0x00bc3e60: ldr r0, [pc, #0xb8]
0x00bc3e62: str r6, [sp, #0xdc]
0x00bc3e64: add r0, pc
0x00bc3e66: strb.w r8, [sp, #0xd8]
0x00bc3e6a: adds r0, #8
0x00bc3e6c: str r0, [sp, #0x1c]
0x00bc3e6e: adr r1, #0xb0
0x00bc3e70: mov r0, r5
0x00bc3e72: bl #0xbc3f84
0x00bc3e76: mov r5, r0
0x00bc3e78: ldr r0, [r5]
0x00bc3e7a: ldr r0, [r0, #-0xc]
0x00bc3e7e: add r0, r5
0x00bc3e80: movs r1, #8
0x00bc3e82: movs r2, #0x4a
0x00bc3e84: bl #0xbbe014
0x00bc3e88: mov r0, r5
0x00bc3e8a: mov r1, r4
0x00bc3e8c: blx #0xe65ca8
0x00bc3e90: add r0, sp, #0x1c
0x00bc3e92: bl #0xbbdd2c
0x00bc3e96: ldr r0, [pc, #0xa4]
0x00bc3e98: add r0, pc
0x00bc3e9a: blx #0x280d20
0x00bc3e9e: ldr r0, [pc, #0xa0]
0x00bc3ea0: ldr r1, [sp, #0x1a4]
0x00bc3ea2: add r0, pc
0x00bc3ea4: ldr r0, [r0]
0x00bc3ea6: ldr r0, [r0]
0x00bc3ea8: subs r0, r0, r1
0x00bc3eaa: itttt eq
0x00bc3eac: moveq r0, #4
0x00bc3eae: movteq r0, #1
0x00bc3eb2: addeq sp, #0x1a8
0x00bc3eb4: ldreq r8, [sp], #4
0x00bc3eb8: it eq
0x00bc3eba: popeq {r4, r5, r6, r7, pc}
0x00bc3ebc: blx #0x280bac
0x00bc3ec0: mov r4, r0
0x00bc3ec2: add r0, sp, #0xe0
0x00bc3ec4: bl #0xbbdd2c
0x00bc3ec8: b #0xbc3ed2
0x00bc3eca: mov r4, r0
0x00bc3ecc: add r0, sp, #0x1c
0x00bc3ece: bl #0xbbdd2c
0x00bc3ed2: mov r0, r4
0x00bc3ed4: blx #0xe659c0
0x00bc3ed8: bl #0xbbda08
```

### `Java_com_socialquantum_acountry_GameMain_nativeInit`

```text
0x00bc4574: push {r4, r5, r7, lr}
0x00bc4576: add r7, sp, #8
0x00bc4578: sub.w sp, sp, #0x258
0x00bc457c: mov r5, r0
0x00bc457e: ldr r0, [pc, #0x1cc]
0x00bc4580: adr r2, #0x1cc
0x00bc4582: mov r4, r1
0x00bc4584: add r0, pc
0x00bc4586: mov r1, r5
0x00bc4588: ldr r0, [r0]
0x00bc458a: ldr r0, [r0]
0x00bc458c: str r0, [sp, #0x254]
0x00bc458e: mov r0, sp
0x00bc4590: bl #0xbc4288
0x00bc4594: ldr r0, [pc, #0x1ec]
0x00bc4596: add r0, pc
0x00bc4598: ldr r0, [r0]
0x00bc459a: cbz r0, #0xbc45a8
0x00bc459c: mov r1, r5
0x00bc459e: mov r2, r4
0x00bc45a0: bl #0xbca1cc
0x00bc45a4: mov r4, r0
0x00bc45a6: b #0xbc45fa
0x00bc45a8: ldr r0, [pc, #0x1dc]
0x00bc45aa: movs r1, #3
0x00bc45ac: str r1, [sp, #0x194]
0x00bc45ae: add r0, pc
0x00bc45b0: adds r0, #8
0x00bc45b2: str r0, [sp, #0x190]
0x00bc45b4: add r0, sp, #0x190
0x00bc45b6: movs r1, #0x10
0x00bc45b8: adds r0, #8
0x00bc45ba: blx #0xe659a0
0x00bc45be: ldr r0, [pc, #0x1cc]
0x00bc45c0: adr r2, #0x1d0
0x00bc45c2: ldr r1, [pc, #0x1cc]
0x00bc45c4: add r0, pc
0x00bc45c6: str r2, [sp, #0x250]
0x00bc45c8: add r1, pc
0x00bc45ca: adds r0, #8
0x00bc45cc: movs r2, #0
0x00bc45ce: strb.w r2, [sp, #0x24c]
0x00bc45d2: str r0, [sp, #0x190]
0x00bc45d4: add r0, sp, #0x190
0x00bc45d6: bl #0xbc47c0
0x00bc45da: mov r4, r0
0x00bc45dc: adr r1, #0x170
0x00bc45de: mov r0, r4
0x00bc45e0: movs r2, #0x33
0x00bc45e2: blx #0xe659e0
0x00bc45e6: ldr r1, [pc, #0x1b0]
0x00bc45e8: add r1, pc
0x00bc45ea: mov r0, r4
0x00bc45ec: movs r2, #0x13
0x00bc45ee: blx #0xe659e0
0x00bc45f2: add r0, sp, #0x190
0x00bc45f4: bl #0xbbdd2c
0x00bc45f8: movs r4, #0
0x00bc45fa: ldrd r1, r0, [sp]
0x00bc45fe: bl #0xbd3ec8
0x00bc4602: ldr r0, [pc, #0x1b8]
0x00bc4604: ldr r1, [sp, #0x254]
0x00bc4606: add r0, pc
0x00bc4608: ldr r0, [r0]
0x00bc460a: ldr r0, [r0]
0x00bc460c: subs r0, r0, r1
0x00bc460e: ittt eq
0x00bc4610: moveq r0, r4
0x00bc4612: addeq.w sp, sp, #0x258
0x00bc4616: popeq {r4, r5, r7, pc}
0x00bc4618: blx #0x280bac
0x00bc461c: mov r5, r1
0x00bc461e: mov r4, r0
0x00bc4620: add r0, sp, #0x190
0x00bc4622: bl #0xbbdd2c
0x00bc4626: b #0xbc462c
0x00bc4628: mov r5, r1
0x00bc462a: mov r4, r0
0x00bc462c: mov r0, r4
0x00bc462e: blx #0x280bb8
0x00bc4632: mov r4, r0
0x00bc4634: cmp r5, #2
0x00bc4636: bne #0xbc46a0
0x00bc4638: ldr r0, [pc, #0x170]
0x00bc463a: movs r1, #5
0x00bc463c: str r1, [sp, #0xc]
0x00bc463e: add r0, pc
0x00bc4640: adds r0, #8
0x00bc4642: str r0, [sp, #8]
0x00bc4644: add r0, sp, #8
0x00bc4646: movs r1, #0x10
0x00bc4648: adds r0, #8
0x00bc464a: blx #0xe659a0
0x00bc464e: ldr r0, [pc, #0x160]
0x00bc4650: adr r2, #0x140
0x00bc4652: ldr r1, [pc, #0x160]
0x00bc4654: add r0, pc
0x00bc4656: str r2, [sp, #0xc8]
0x00bc4658: add r1, pc
0x00bc465a: adds r0, #8
0x00bc465c: movs r2, #0
0x00bc465e: strb.w r2, [sp, #0xc4]
0x00bc4662: str r0, [sp, #8]
0x00bc4664: add r0, sp, #8
0x00bc4666: bl #0xbc4800
0x00bc466a: mov r5, r0
0x00bc466c: adr r1, #0xe0
0x00bc466e: mov r0, r5
0x00bc4670: movs r2, #0x33
0x00bc4672: blx #0xe659e0
0x00bc4676: ldr r1, [pc, #0x140]
0x00bc4678: add r1, pc
0x00bc467a: mov r0, r5
0x00bc467c: movs r2, #0x12
0x00bc467e: blx #0xe659e0
0x00bc4682: ldr r0, [r4]
0x00bc4684: ldr r1, [r0, #8]
0x00bc4686: mov r0, r4
0x00bc4688: blx r1
0x00bc468a: mov r4, r0
0x00bc468c: cbz r4, #0xbc46f6
0x00bc468e: mov r0, r4
0x00bc4690: blx #0x280bd0
0x00bc4694: mov r2, r0
0x00bc4696: mov r0, r5
0x00bc4698: mov r1, r4
0x00bc469a: blx #0xe659e0
0x00bc469e: b #0xbc4708
0x00bc46a0: ldr r0, [pc, #0xf8]
0x00bc46a2: movs r1, #5
0x00bc46a4: str r1, [sp, #0xd0]
0x00bc46a6: add r0, pc
0x00bc46a8: adds r0, #8
0x00bc46aa: str r0, [sp, #0xcc]
0x00bc46ac: add r0, sp, #0xcc
0x00bc46ae: movs r1, #0x10
0x00bc46b0: adds r0, #8
0x00bc46b2: blx #0xe659a0
0x00bc46b6: ldr r0, [pc, #0xe8]
0x00bc46b8: adr r2, #0xd8
0x00bc46ba: ldr r1, [pc, #0xe8]
0x00bc46bc: add r0, pc
0x00bc46be: str r2, [sp, #0x18c]
0x00bc46c0: add r1, pc
0x00bc46c2: adds r0, #8
0x00bc46c4: movs r2, #0
0x00bc46c6: strb.w r2, [sp, #0x188]
0x00bc46ca: str r0, [sp, #0xcc]
0x00bc46cc: add r0, sp, #0xcc
0x00bc46ce: bl #0xbc4800
0x00bc46d2: mov r4, r0
0x00bc46d4: adr r1, #0x78
0x00bc46d6: mov r0, r4
0x00bc46d8: movs r2, #0x33
0x00bc46da: blx #0xe659e0
0x00bc46de: ldr r1, [pc, #0xc8]
0x00bc46e0: add r1, pc
0x00bc46e2: mov r0, r4
0x00bc46e4: movs r2, #0x1a
0x00bc46e6: blx #0xe659e0
0x00bc46ea: add r0, sp, #0xcc
0x00bc46ec: bl #0xbbdd2c
0x00bc46f0: blx #0x280bf4
0x00bc46f4: b #0xbc45f8
0x00bc46f6: ldr r0, [r5]
0x00bc46f8: ldr r0, [r0, #-0xc]
0x00bc46fc: add r0, r5
0x00bc46fe: ldr r1, [r0, #0x14]
0x00bc4700: orr r1, r1, #1
0x00bc4704: blx #0xe65aa4
0x00bc4708: add r0, sp, #8
0x00bc470a: bl #0xbbdd2c
0x00bc470e: blx #0x280bf4
0x00bc4712: b #0xbc45f8
0x00bc4714: mov r4, r0
0x00bc4716: b #0xbc473a
0x00bc4718: mov r4, r0
0x00bc471a: b #0xbc4736
0x00bc471c: mov r4, r0
0x00bc471e: b #0xbc4728
0x00bc4720: mov r4, r0
0x00bc4722: add r0, sp, #0xcc
0x00bc4724: bl #0xbbdd2c
0x00bc4728: blx #0x280bf4
0x00bc472c: b #0xbc473a
0x00bc472e: mov r4, r0
0x00bc4730: add r0, sp, #8
0x00bc4732: bl #0xbbdd2c
0x00bc4736: blx #0x280bf4
0x00bc473a: ldrd r1, r0, [sp]
0x00bc473e: bl #0xbd3ec8
0x00bc4742: mov r0, r4
0x00bc4744: blx #0xe659c0
0x00bc4748: bl #0xbbda08
0x00bc474c: stc p2, c0, [r8, #0x60]!
0x00bc4750: str r2, [r1, #0x14]
0x00bc4752: str r6, [r6, #0x14]
0x00bc4754: str r7, [r3, #0x34]
0x00bc4756: ldr r7, [r5, #0x54]
0x00bc4758: strb r7, [r3, #0xd]
0x00bc475a: str r7, [r5, #0x34]
0x00bc475c: str r1, [r5, #0x14]
0x00bc475e: strb r4, [r5, #5]
0x00bc4760: str r5, [r6, #0x14]
0x00bc4762: strb r6, [r5, #0x11]
0x00bc4764: ldr r5, [r6, #0x54]
0x00bc4766: str r7, [r3, #0x14]
0x00bc4768: ldr r3, [r4, #0x74]
0x00bc476a: ldr r5, [r6, #0x64]
0x00bc476c: strb r4, [r6, #9]
0x00bc476e: ldrsh r1, [r7, r5]
0x00bc4770: str r7, [r0, #0x14]
0x00bc4772: str r5, [r5, #0x54]
0x00bc4774: str r5, [r1, #0x14]
0x00bc4776: ldr r1, [r5, #0x64]
0x00bc4778: ldr r7, [r3, #0x64]
0x00bc477a: strb r1, [r4, #0x11]
0x00bc477c: strb r1, [r5, #0x19]
0x00bc477e: ldr r1, [pc, #0x194]
0x00bc4780: ldr r6, [r5, #0x14]
0x00bc4782: lsls r4, r6, #1
0x00bc4784: ldrh r2, [r6, #0x32]
0x00bc4786: lsls r1, r3, #8
0x00bc4788: adds r6, r1, #6
0x00bc478a: lsls r7, r0, #8
0x00bc478c: adds r4, r5, #6
0x00bc478e: lsls r7, r0, #8
0x00bc4790: orns r1, r8, #0x738000
0x00bc4794: str r3, [r2, r5]
0x00bc4796: lsls r3, r0, #1
0x00bc4798: orn r1, r5, #0x738000
0x00bc479c: adds r6, r2, #2
0x00bc479e: lsls r7, r0, #8
0x00bc47a0: adds r0, r3, #2
0x00bc47a2: lsls r7, r0, #8
```

### `Java_com_socialquantum_acountry_GameMain_nativeSetPaths`

```text
0x00bc4e74: push {r4, r5, r6, r7, lr}
0x00bc4e76: add r7, sp, #0xc
0x00bc4e78: str r8, [sp, #-0x4]!
0x00bc4e7c: sub.w sp, sp, #0x268
0x00bc4e80: mov r4, r0
0x00bc4e82: ldr r0, [pc, #0x228]
0x00bc4e84: mov r6, r2
0x00bc4e86: adr r2, #0x228
0x00bc4e88: add r0, pc
0x00bc4e8a: mov r1, r4
0x00bc4e8c: mov r8, r3
0x00bc4e8e: ldr r0, [r0]
0x00bc4e90: ldr r0, [r0]
0x00bc4e92: str r0, [sp, #0x264]
0x00bc4e94: add r0, sp, #0x10
0x00bc4e96: bl #0xbc4288
0x00bc4e9a: ldr r0, [pc, #0x24c]
0x00bc4e9c: add r0, pc
0x00bc4e9e: ldr r5, [r0]
0x00bc4ea0: cbz r5, #0xbc4ee0
0x00bc4ea2: add r0, sp, #0xc
0x00bc4ea4: mov r1, r4
0x00bc4ea6: mov r2, r6
0x00bc4ea8: bl #0xbbd7b8
0x00bc4eac: add r0, sp, #8
0x00bc4eae: mov r1, r4
0x00bc4eb0: mov r2, r8
0x00bc4eb2: bl #0xbbd7b8
0x00bc4eb6: ldr r2, [r7, #8]
0x00bc4eb8: add r0, sp, #4
0x00bc4eba: mov r1, r4
0x00bc4ebc: bl #0xbbd7b8
0x00bc4ec0: add r1, sp, #0xc
0x00bc4ec2: add r2, sp, #8
0x00bc4ec4: add r3, sp, #4
0x00bc4ec6: mov r0, r5
0x00bc4ec8: bl #0xbcc630
0x00bc4ecc: add r0, sp, #4
0x00bc4ece: blx #0xe659b0
0x00bc4ed2: add r0, sp, #8
0x00bc4ed4: blx #0xe659b0
0x00bc4ed8: add r0, sp, #0xc
0x00bc4eda: blx #0xe659b0
0x00bc4ede: b #0xbc4f30
0x00bc4ee0: ldr r0, [pc, #0x208]
0x00bc4ee2: movs r1, #3
0x00bc4ee4: str r1, [sp, #0x1a4]
0x00bc4ee6: add r0, pc
0x00bc4ee8: adds r0, #8
0x00bc4eea: str r0, [sp, #0x1a0]
0x00bc4eec: add r0, sp, #0x1a0
0x00bc4eee: movs r1, #0x10
0x00bc4ef0: adds r0, #8
0x00bc4ef2: blx #0xe659a0
0x00bc4ef6: ldr r0, [pc, #0x1f8]
0x00bc4ef8: adr r2, #0x1fc
0x00bc4efa: ldr r1, [pc, #0x1f8]
0x00bc4efc: add r0, pc
0x00bc4efe: str r2, [sp, #0x260]
0x00bc4f00: add r1, pc
0x00bc4f02: adds r0, #8
0x00bc4f04: movs r2, #0
0x00bc4f06: strb.w r2, [sp, #0x25c]
0x00bc4f0a: str r0, [sp, #0x1a0]
0x00bc4f0c: add r0, sp, #0x1a0
0x00bc4f0e: bl #0xbc47c0
0x00bc4f12: mov r4, r0
0x00bc4f14: adr r1, #0x198
0x00bc4f16: mov r0, r4
0x00bc4f18: movs r2, #0x37
0x00bc4f1a: blx #0xe659e0
0x00bc4f1e: ldr r1, [pc, #0x1dc]
0x00bc4f20: add r1, pc
0x00bc4f22: mov r0, r4
0x00bc4f24: movs r2, #0x13
0x00bc4f26: blx #0xe659e0
0x00bc4f2a: add r0, sp, #0x1a0
0x00bc4f2c: bl #0xbbdd2c
0x00bc4f30: ldrd r1, r0, [sp, #0x10]
0x00bc4f34: bl #0xbd3ec8
0x00bc4f38: ldr r0, [pc, #0x1e4]
0x00bc4f3a: ldr r1, [sp, #0x264]
0x00bc4f3c: add r0, pc
0x00bc4f3e: ldr r0, [r0]
0x00bc4f40: ldr r0, [r0]
0x00bc4f42: subs r0, r0, r1
0x00bc4f44: ittt eq
0x00bc4f46: addeq.w sp, sp, #0x268
0x00bc4f4a: ldreq r8, [sp], #4
0x00bc4f4e: popeq {r4, r5, r6, r7, pc}
0x00bc4f50: blx #0x280bac
0x00bc4f54: mov r4, r1
0x00bc4f56: mov r5, r0
0x00bc4f58: add r0, sp, #4
0x00bc4f5a: blx #0xe659b0
0x00bc4f5e: b #0xbc4f7e
0x00bc4f60: b #0xbc4f6e
0x00bc4f62: mov r4, r1
0x00bc4f64: mov r5, r0
0x00bc4f66: add r0, sp, #0x1a0
0x00bc4f68: bl #0xbbdd2c
0x00bc4f6c: b #0xbc4f8a
0x00bc4f6e: mov r4, r1
0x00bc4f70: mov r5, r0
0x00bc4f72: b #0xbc4f8a
0x00bc4f74: mov r4, r1
0x00bc4f76: mov r5, r0
0x00bc4f78: b #0xbc4f84
0x00bc4f7a: mov r4, r1
0x00bc4f7c: mov r5, r0
0x00bc4f7e: add r0, sp, #8
0x00bc4f80: blx #0xe659b0
0x00bc4f84: add r0, sp, #0xc
0x00bc4f86: blx #0xe659b0
0x00bc4f8a: mov r0, r5
0x00bc4f8c: blx #0x280bb8
0x00bc4f90: mov r5, r0
0x00bc4f92: cmp r4, #2
0x00bc4f94: bne #0xbc4ffe
0x00bc4f96: ldr r0, [pc, #0x178]
0x00bc4f98: movs r1, #5
0x00bc4f9a: str r1, [sp, #0x1c]
0x00bc4f9c: add r0, pc
0x00bc4f9e: adds r0, #8
0x00bc4fa0: str r0, [sp, #0x18]
0x00bc4fa2: add r0, sp, #0x18
0x00bc4fa4: movs r1, #0x10
0x00bc4fa6: adds r0, #8
0x00bc4fa8: blx #0xe659a0
0x00bc4fac: ldr r0, [pc, #0x164]
0x00bc4fae: adr r2, #0x148
0x00bc4fb0: ldr r1, [pc, #0x164]
0x00bc4fb2: add r0, pc
0x00bc4fb4: str r2, [sp, #0xd8]
0x00bc4fb6: add r1, pc
0x00bc4fb8: adds r0, #8
0x00bc4fba: movs r2, #0
0x00bc4fbc: strb.w r2, [sp, #0xd4]
0x00bc4fc0: str r0, [sp, #0x18]
0x00bc4fc2: add r0, sp, #0x18
0x00bc4fc4: bl #0xbc4800
0x00bc4fc8: mov r4, r0
0x00bc4fca: adr r1, #0xe4
0x00bc4fcc: mov r0, r4
0x00bc4fce: movs r2, #0x37
0x00bc4fd0: blx #0xe659e0
0x00bc4fd4: ldr r1, [pc, #0x144]
0x00bc4fd6: add r1, pc
0x00bc4fd8: mov r0, r4
0x00bc4fda: movs r2, #0x12
0x00bc4fdc: blx #0xe659e0
0x00bc4fe0: ldr r0, [r5]
0x00bc4fe2: ldr r1, [r0, #8]
0x00bc4fe4: mov r0, r5
0x00bc4fe6: blx r1
0x00bc4fe8: mov r5, r0
0x00bc4fea: cbz r5, #0xbc5054
0x00bc4fec: mov r0, r5
0x00bc4fee: blx #0x280bd0
0x00bc4ff2: mov r2, r0
0x00bc4ff4: mov r0, r4
0x00bc4ff6: mov r1, r5
0x00bc4ff8: blx #0xe659e0
0x00bc4ffc: b #0xbc5066
0x00bc4ffe: ldr r0, [pc, #0x100]
0x00bc5000: movs r1, #5
0x00bc5002: str r1, [sp, #0xe0]
0x00bc5004: add r0, pc
0x00bc5006: adds r0, #8
0x00bc5008: str r0, [sp, #0xdc]
0x00bc500a: add r0, sp, #0xdc
0x00bc500c: movs r1, #0x10
0x00bc500e: adds r0, #8
0x00bc5010: blx #0xe659a0
0x00bc5014: ldr r0, [pc, #0xec]
0x00bc5016: adr r2, #0xe0
0x00bc5018: ldr r1, [pc, #0xec]
0x00bc501a: add r0, pc
0x00bc501c: str r2, [sp, #0x19c]
0x00bc501e: add r1, pc
0x00bc5020: adds r0, #8
0x00bc5022: movs r2, #0
0x00bc5024: strb.w r2, [sp, #0x198]
0x00bc5028: str r0, [sp, #0xdc]
0x00bc502a: add r0, sp, #0xdc
0x00bc502c: bl #0xbc4800
0x00bc5030: mov r4, r0
0x00bc5032: adr r1, #0x7c
0x00bc5034: mov r0, r4
0x00bc5036: movs r2, #0x37
0x00bc5038: blx #0xe659e0
0x00bc503c: ldr r1, [pc, #0xcc]
0x00bc503e: add r1, pc
0x00bc5040: mov r0, r4
0x00bc5042: movs r2, #0x1a
0x00bc5044: blx #0xe659e0
0x00bc5048: add r0, sp, #0xdc
0x00bc504a: bl #0xbbdd2c
0x00bc504e: blx #0x280bf4
0x00bc5052: b #0xbc4f30
0x00bc5054: ldr r0, [r4]
0x00bc5056: ldr r0, [r0, #-0xc]
0x00bc505a: add r0, r4
0x00bc505c: ldr r1, [r0, #0x14]
0x00bc505e: orr r1, r1, #1
0x00bc5062: blx #0xe65aa4
0x00bc5066: add r0, sp, #0x18
0x00bc5068: bl #0xbbdd2c
0x00bc506c: blx #0x280bf4
0x00bc5070: b #0xbc4f30
0x00bc5072: mov r4, r0
0x00bc5074: b #0xbc5098
0x00bc5076: mov r4, r0
0x00bc5078: b #0xbc5094
0x00bc507a: mov r4, r0
0x00bc507c: b #0xbc5086
0x00bc507e: mov r4, r0
0x00bc5080: add r0, sp, #0xdc
0x00bc5082: bl #0xbbdd2c
0x00bc5086: blx #0x280bf4
0x00bc508a: b #0xbc5098
0x00bc508c: mov r4, r0
0x00bc508e: add r0, sp, #0x18
0x00bc5090: bl #0xbbdd2c
0x00bc5094: blx #0x280bf4
0x00bc5098: ldrd r1, r0, [sp, #0x10]
0x00bc509c: bl #0xbd3ec8
0x00bc50a0: mov r0, r4
0x00bc50a2: blx #0xe659c0
0x00bc50a6: bl #0xbbda08
0x00bc50aa: nop
0x00bc50ac: b #0xbc49f8
0x00bc50ae: lsls r0, r3, #8
0x00bc50b0: str r2, [r1, #0x14]
0x00bc50b2: str r6, [r6, #0x14]
0x00bc50b4: str r7, [r3, #0x34]
0x00bc50b6: ldr r7, [r5, #0x54]
0x00bc50b8: strb r7, [r3, #0xd]
0x00bc50ba: str r7, [r5, #0x34]
0x00bc50bc: str r1, [r5, #0x14]
0x00bc50be: strb r4, [r5, #5]
0x00bc50c0: str r5, [r6, #0x14]
0x00bc50c2: strb r6, [r5, #0x11]
0x00bc50c4: ldr r5, [r6, #0x54]
0x00bc50c6: str r7, [r3, #0x14]
0x00bc50c8: ldr r3, [r4, #0x74]
0x00bc50ca: ldr r5, [r6, #0x64]
0x00bc50cc: strb r4, [r6, #9]
0x00bc50ce: ldrsh r1, [r7, r5]
0x00bc50d0: str r7, [r0, #0x14]
0x00bc50d2: str r5, [r5, #0x54]
0x00bc50d4: str r5, [r1, #0x14]
0x00bc50d6: ldr r1, [r5, #0x64]
0x00bc50d8: ldr r7, [r3, #0x64]
0x00bc50da: strb r1, [r4, #0x11]
0x00bc50dc: strb r1, [r5, #0x19]
0x00bc50de: strh r5, [r4, r5]
0x00bc50e0: strb r5, [r4, #0x11]
0x00bc50e2: str r0, [r2, #0x14]
0x00bc50e4: ldr r4, [r6, #4]
0x00bc50e6: lsls r3, r6, #1
0x00bc50e8: strh r4, [r5, #0x2a]
0x00bc50ea: lsls r1, r3, #8
0x00bc50ec: asrs r6, r2, #0x11
0x00bc50ee: lsls r7, r0, #8
0x00bc50f0: asrs r4, r6, #0x11
0x00bc50f2: lsls r7, r0, #8
0x00bc50f4: adc.w r1, r0, r7, asr #3
0x00bc50f8: str r3, [r2, r5]
0x00bc50fa: lsls r3, r0, #1
```

### `Java_com_socialquantum_acountry_NetDownloader_onHttpRequestExecute`

```text
0x00bbe110: bx lr
```
