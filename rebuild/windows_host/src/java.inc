#include "smile.h"

static string utf8(const u16string& s) {
    if (s.empty()) return {};
    static_assert(sizeof(wchar_t) == sizeof(char16_t));
    const auto w = reinterpret_cast<const wchar_t*>(s.data());
    int n = WideCharToMultiByte(CP_UTF8, 0, w, int(s.size()), nullptr, 0, nullptr, nullptr);
    check(n > 0, "UTF8 length");
    string out(n, 0);
    check(WideCharToMultiByte(CP_UTF8, 0, w, int(s.size()), out.data(), n, nullptr, nullptr) == n,
          "UTF8 conversion");
    return out;
}
static u16string unicode(const string& s) {
    if (s.empty()) return {};
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), int(s.size()), nullptr, 0);
    check(n > 0, "UTF-8 decode");
    u16string out(n, 0);
    check(MultiByteToWideChar(CP_UTF8, 0, s.data(), int(s.size()), reinterpret_cast<wchar_t*>(out.data()), n) ==
              n,
          "UTF-16 conversion");
    return out;
}
bool Machine::javaMethod(const string& type, const string& method, u32 self, u32 mid) {
    auto& r = cpu.Regs();
    const auto& m = java.members.at(mid);
    const u32 slotId = (r[15] - GATE - 2) / 4;
    const auto& op = java.slots.at(slotId);
    auto argument = [&](u32 i) {
        if (op.ends_with("MethodV") || op == "NewObjectV") return bus.load<u32>(r[3] + 4 * i);
        if (op.ends_with("MethodA") || op == "NewObjectA") return bus.load<u32>(r[3] + 8 * i);
        if (op.ends_with("Method") || op == "NewObject") return i ? bus.load<u32>(r[13] + 4 * (i - 1)) : r[3];
        throw runtime_error("not a JNI method");
    };
    if (tracing && type != "java/lang/String")
        printf("java %s.%s%s\n", type.c_str(), method.c_str(), m.desc.c_str());
    if (type == "java/lang/String" && method == "getBytes" && m.desc == "(Ljava/lang/String;)[B") {
        check(java.stringAt(argument(0)) == "UTF-8", "unexpected encoding");
        auto s = utf8(java.expect(self, "java/lang/String")->text);
        auto a = make_shared<Object>(Object{"[B"});
        a->bytes.assign(s.begin(), s.end());
        r[0] = java.ref(a);
        if (tracing && !stage.starts_with("PlatformUI.")) printf("utf8 %.120s\n", s.c_str());
        return true;
    }
    if (type == "java/lang/String" && method == "<init>" && m.desc == "([BLjava/lang/String;)V") {
        const auto o = java.expect(argument(0), "[B");
        check(java.stringAt(argument(1)) == "UTF-8", "unsupported encoding");
        r[0] = java.str(unicode(string(o->bytes.begin(), o->bytes.end())));
        return true;
    }
    if (type == GAME) {
        static const set<string> adapters{"getSharedPrefs",
                                          "getPlatformUI",
                                          "getPurchaseAdapter",
                                          "getSoundManager",
                                          "getNetworkFactory",
                                          "getStatisticsAdapter",
                                          "getLocalNotificationsMgr",
                                          "getChatClientAdapter",
                                          "getAppActiveDir",
                                          "getCountryView",
                                          "instance"};
        if (adapters.contains(method) && m.desc.starts_with("()L") && m.desc.back() == ';') {
            r[0] = java.singleton(m.desc.substr(3, m.desc.size() - 4));
            return true;
        }
        if (method == "getUID") {
            r[0] = java.str("40700000-0000-4000-8000-000000000001");
            return true;
        }
    }
    if (type == GAME && op == "GetObjectField" && m.desc.starts_with('L')) {
        static const set<string> fields{
            "mCountry",           "net_downloader",    "soc_net_factory", "prefs",
            "sound_manager",      "inapp_purchase",    "platformUI",      "statistics",
            "localNotifications", "chatClientAdapter", "m_AppActiveDir",  "mGLView"};
        if (!fields.contains(method)) return false;
        r[0] = java.singleton(m.desc.substr(1, m.desc.size() - 2));
        return true;
    }
    if (type == "com/socialquantum/acountry/SmileService" && method == "makeBytes" && m.desc == "([ID)[I") {
        check(op.ends_with("MethodV"), "SmileService ABI");
        const auto codes = java.expect(argument(0), "[I");
        const auto size = bus.load<double>((r[3] + 4 + 7) & ~7u);
        auto result = make_shared<Object>(Object{"[I"});
        result->elements = smileBitmap(codes->elements, size);
        if (result->elements.size() == 4) fprintf(stderr, "SmileService: empty Windows glyph\n");
        r[0] = java.ref(result);
        return true;
    }
    if (type == PLATFORM) {
        static const set<string> empty{"getAndroidIMEI",       "getAndroidSerial", "getODIN1",
                                       "getMacAddressForWifi", "getAdvertisingId", "getInstallReferrer",
                                       "getAppStoreName"};
        if (method == "getSmileService")
            r[0] = java.singleton("com/socialquantum/acountry/SmileService");
        else if (method == "blockDeviceSleep" || method == "startADSMgr") {
            printf("offline %s\n", method.c_str());
        } else if (method == "generateUUID") {
            GUID id{};
            check(SUCCEEDED(CoCreateGuid(&id)), "UUID");
            char value[48]{};
            snprintf(value, sizeof value, "%08lx-%04x-%04x-%02x%02x-%02x%02x%02x%02x%02x%02x", id.Data1,
                     id.Data2, id.Data3, id.Data4[0], id.Data4[1], id.Data4[2], id.Data4[3], id.Data4[4],
                     id.Data4[5], id.Data4[6], id.Data4[7]);
            r[0] = java.str(value);
        } else if (method == "getInches" || method == "getScale" || method == "getTheme") {
            check(op.ends_with("MethodV"), "device ABI");
            u32 fp = (r[3] + 8 + 7) & ~7u;
            double w = argument(0), h = argument(1);
            const double x = bus.load<double>(fp);
            if (method == "getTheme") {
                r[0] = x < 6.5 ? 1 : 2;
                return true;
            }
            double result = method == "getScale" ? opt.scale(w, h) : hypot(w / x, h / bus.load<double>(fp + 8));
            auto bits = bit_cast<u64>(result);
            r[0] = u32(bits);
            r[1] = u32(bits >> 32);
        } else if (method == "getNetworkReachability")
            r[0] = 1;
        else if (method == "getAndroidID")
            r[0] = java.str("4070000000000001");
        else if (empty.contains(method))
            r[0] = java.str("");
        else if (method == "getFreeDiskSpaceInBytes") {
            r[0] = 0;
            r[1] = 1;
        } else if (method == "setMaxLen" && m.desc == "(I)V") {
            keyboard.maxLength = u32(max(0, int(argument(0))));
        } else if ((method == "setTextByByteArray" && m.desc == "([B)V") ||
                   (method == "setText" && m.desc == "(Ljava/lang/String;)V")) {
            u16string value;
            if (const auto ref = argument(0)) {
                if (method == "setTextByByteArray") {
                    const auto bytes = java.expect(ref, "[B");
                    value = unicode(string(bytes->bytes.begin(), bytes->bytes.end()));
                } else {
                    value = java.expect(ref, "java/lang/String")->text;
                }
            }
            if (keyboard.active)
                desktop.edit({WindowsEditor::Change, keyboard.session, move(value)});
            else
                keyboard.initial = move(value);
        } else if (method == "showKeyboard" && m.desc == "(Ljava/lang/String;I)J") {
            const auto hint = argument(0);
            keyboard.active = true;
            desktop.edit({WindowsEditor::Show, ++keyboard.session, exchange(keyboard.initial, {}), UINT32_MAX,
                          0, hint ? java.expect(hint, "java/lang/String")->text : u16string{}, argument(1)});
            r[0] = 1; // PlatformUI always returns editID = 1L.
            r[1] = 0;
        } else if (method == "hideKeyboard" && m.desc == "(J)V") {
            if (keyboard.active) desktop.edit({WindowsEditor::Hide, keyboard.session});
        } else if (method == "isHeadTreackingAvailable" || method == "getKeyboardHeight")
            r[0] = 0;
        else if (method == "getLocalHour" || method == "getLocalMinute") {
            auto ts = time(nullptr);
            tm utc{};
            check(gmtime_s(&utc, &ts) == 0, "clock");
            r[0] = method == "getLocalHour" ? (utc.tm_hour ? utc.tm_hour : 24) : utc.tm_min;
        } else
            return false;
        return true;
    }
    if (type == "com/socialquantum/acountry/advertising/Statistics" && m.desc.ends_with("V")) {
        printf("offline statistics %s\n", method.c_str());
        return true;
    }
    if (type == "com/socialquantum/acountry/SoundManager" && method != "createAudioSource") {
        // No playback on the automated host.
        if (!m.desc.ends_with("V")) r[0] = 0;
        return true;
    }
    if (type == "com/socialquantum/acountry/ChatClientAdapter" &&
        (((method == "disconnect" || method == "logout") && m.desc == "()V") ||
         ((method == "isConnectionCompleted" || method == "isLoginCompleted" ||
           method == "isChatJoinCompleted") &&
          m.desc == "()Z"))) {
        // The Windows host never connects the external chat adapter.
        r[0] = 0;
        return true;
    }
    if (type == "com/socialquantum/acountry/LocalNotifications" &&
        (method == "clearBackgroundNotifications" || method == "schedule")) {
        r[0] = r[1] = 0;
        return true;
    }
    if (type == IAP) {
        if (method == "isPurchaseAvailable" && m.desc == "()I")
            r[0] = 0; // PaymentSystemGP_R3 returns status OK.
        else if (method == "isQueryPricesSupported" && m.desc == "()Z")
            r[0] = 1;
        else if ((method == "queryPrices" || method == "purchase") && m.desc == "(Ljava/lang/String;)Z") {
            const auto value = argument(0);
            const auto text = value ? utf8(java.expect(value, "java/lang/String")->text) : string{};
            r[0] = method == "queryPrices" ? bank.queryPrices(text) : bank.purchase(text);
            if (!r[0]) fprintf(stderr, "offline bank rejected %s\n", method.c_str());
        } else
            return false;
        return true;
    }
    if (type == "java/util/Set" && method == "toArray" && m.desc == "()[Ljava/lang/Object;") {
        auto keys = make_shared<Object>(Object{"[Ljava/lang/Object;"});
        keys->objects = java.expect(self, "java/util/Set")->objects;
        r[0] = java.ref(keys);
        return true;
    }
    if (type == "com/socialquantum/acountry/socnetapi/NetworkFactory") {
        if (method == "setUseDevServer")
            java.devServer = argument(0) != 0;
        else if (method == "setHttpUserAgent")
            java.userAgent = java.stringAt(argument(0));
        else if (method == "isNetworkAvailable") {
            printf("available network %u\n", argument(0));
            r[0] = argument(0) == 6;
        } else if (method == "createAdapter") {
            auto id = argument(0);
            printf("adapter %u\n", id);
            r[0] = id == 6 ? java.singleton("com/socialquantum/acountry/socnetapi/SQAdapter") : 0;
        } else
            return false;
        return true;
    }
    if (type == "com/socialquantum/acountry/socnetapi/SQAdapter") {
        if (method == "getFlags" || method == "queryFriends" || method == "getSocialRequest")
            r[0] = 0;
        else if (method == "isLogged")
            r[0] = java.loggedIn;
        else if (method == "deInit")
            java.loggedIn = false;
        else if (method == "login") {
            printf("login host %s\n", java.stringAt(argument(0)).c_str());
            return false;
        } else
            return false;
        return true;
    }
    if (type == "java/util/HashMap") {
        if (method == "<init>") {
            r[0] = java.ref(make_shared<Object>(Object{type}));
            return true;
        }
        auto& mapp = java.expect(self, "java/util/HashMap")->dictionary;
        if (method == "put") {
            auto& entry = mapp[java.stringAt(argument(0))];
            auto previous = exchange(entry, java.get(argument(1)));
            r[0] = java.ref(previous);
        } else if (method == "size")
            r[0] = u32(mapp.size());
        else if (method == "clear")
            mapp.clear();
        else if (method == "keySet" && m.desc == "()Ljava/util/Set;") {
            auto keys = make_shared<Object>(Object{"java/util/Set"});
            for (const auto& [key, value] : mapp)
                keys->objects.push_back(make_shared<Object>(Object{"java/lang/String", decodeModified(key)}));
            r[0] = java.ref(keys);
        } else if (method == "get") {
            auto k = mapp.find(java.stringAt(argument(0)));
            r[0] = k == mapp.end() ? 0 : java.ref(k->second);
        } else
            return false;
        return true;
    }
    if (type == "com/socialquantum/acountry/Preferences") {
        auto a = argument(0), b = argument(1);
        string key = (a ? java.stringAt(a) : "null") + "_@_" + (b ? java.stringAt(b) : "null");
        auto it = java.prefs.find(key);
        bool hit = it != java.prefs.end();
        if (tracing) printf("pref %s %s hit=%u\n", method.c_str(), key.c_str(), hit);
        if (method == "contains") {
            r[0] = hit;
            return true;
        }
        const bool str = method.ends_with("String"), wide = method.ends_with("Long");
        const auto lo = argument(2);
        u64 v = lo;
        if (wide) v |= u64(argument(3)) << 32;
        if (method.starts_with("get")) {
            if (str) {
                r[0] = hit ? java.str(get<u16string>(it->second)) : java.ref(java.get(lo));
            } else {
                if (hit) v = get<u64>(it->second);
                r[0] = u32(v);
                if (wide) r[1] = u32(v >> 32);
            }
        } else if (method.starts_with("set")) {
            if (str) {
                if (lo)
                    java.prefs[key] = java.expect(lo, "java/lang/String")->text;
                else
                    java.prefs.erase(key);
            } else
                java.prefs[key] = v;
            r[0] = 1;
        } else
            return false;
        return true;
    }
    return false;
}

void Machine::dispatchBank() {
    // A callback can itself trigger another Java request. Defer that to the next frame.
    for (auto left = bank.pending.size(); left; --left) {
        auto event = move(bank.pending.front());
        bank.pending.pop_front();
        if (auto products = get_if<OfflineBank::Prices>(&event)) {
            auto priceMap = [&](const char16_t* text) {
                auto result = make_shared<Object>(Object{"java/util/HashMap"});
                auto value = make_shared<Object>(Object{"java/lang/String", text});
                for (const auto& sku : *products)
                    result->dictionary.emplace(modified(unicode(sku)), value);
                return java.ref(result);
            };
            invoke("InAppPurchase.nativeOnLoadPrices",
                   {priceMap(u"$0.00"), priceMap(u"0.00"), priceMap(u"USD")});
            printf("offline bank prices=%zu\n", products->size());
        } else {
            const auto& purchase = get<OfflineBank::Purchase>(event);
            const auto accepted =
                invoke("InAppPurchase.nativePurchaseComplete",
                       {java.str(unicode(purchase.product)), java.str(unicode(purchase.transaction)), java.str("3")});
            printf("offline bank product=%s accepted=%u\n", purchase.product.c_str(), accepted & 255);
        }
    }
}
