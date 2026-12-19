# Backlog – éjszakai fejlesztés

Ezt a listát az éjszakai felhős fejlesztő agent olvassa. Mindig a legfelső nyitott (`- [ ]`) tételt veszi elő, amely nincs `[BLOKKOLT]` jelöléssel. A sorrendet és a tételeket Attila bármikor átírhatja.

Jelölések:
- `[JÓVÁHAGYÁS]` – a PR nem mergelődik automatikusan, Attila hagyja jóvá (migráció, fizetés, jogosultság, törlés, éles környezeti változó).
- `[BLOKKOLT: ok]` – külső feltételre vár, az agent kihagyja.
- Kész tételnél az agent `- [x]`-re állítja, és mögé írja a PR számát és a dátumot.

## Nyitott

Karbantartási sáv a ROADMAP szerint. A `CLAUDE.md` szabályai (természetes magyar szövegezés, akadálymentesség, eval prompt-változáskor, valódi Garmin-fiók tilalma) minden tételre érvényesek.

- [x] A pandas `Timedelta` elavulási figyelmeztetésének javítása (`goal_advice.py` 316. sor és a tesztek): kifejezett egység, hogy egy NumPy-frissítés ne törje el. A pytest figyelmeztetések száma csökkenjen. (#71, 2026-12-18)
- [x] Pulzuszóna-payloadok schema-drift ellenőrzése a nyilvános garminconnect-válaszforma szerinti fixture-ökkel (ROADMAP: Következő P1 finomítások). (#72, 2026-12-19)
- [x] Anonimizáló mentőszkript a pulzuszóna-fixture-höz (Attila kérése, 2026-12-19): `scripts/capture_hr_zone_fixture.py`, amelyet Attila a saját gépén futtat a saját Garmin-munkamenetével. Csak olvas: egy megadott kardióaktivitás `get_activity_hr_in_timezones` válaszát kéri le, és a `tests/fixtures/hr_zone_payloads.json` formátumában írja ki, `anonymized_real_device_shape` eredettel. Az anonimizálás kiszűr minden azonosítót, időbélyeget, nevet és eszközadatot, a zónák szerkezete és a számok maradnak. A szkript a mentés előtt kiírja, mit hagyott meg, és semmit nem küld sehová. Tesztelés szintetikus válasszal; valódi fiókot az agent nem használ. (#77, 2026-12-19)
- [ ] [BLOKKOLT: Attila lefuttatja a mentőszkriptet, és a kimenetet a repóba teszi vagy átadja] Pulzuszóna-fixture saját, valós eszközről vett, anonimizált `get_activity_hr_in_timezones` válaszból, a fenti szkripttel.
- [x] Zónaperc-részletlekérés, ha az aktivitás payloadja nem tartalmaz zónaperceket (ROADMAP: Ismert korlátok). (#74, 2026-12-19)
Pro előfizetés (Attila döntése, 2026-12-19): 2 990 Ft/hó vagy 29 900 Ft/év, bruttó árként kiírva; 14 napos próba kártya nélkül, utána a Pro funkciók lezárulnak, az adatok megmaradnak. Ingyenes marad: Garmin-szinkron, dashboard, napi edzésdöntés, alap tippek. Pro: Edzőtárs, eseményfelkészülési tervek, korosztályos összevetés, letölthető heti jelentés. Fizetés: Stripe Checkout és ügyfélportál (Attila kérte, új szolgáltatóként engedélyezett). Minden lépés a `PRO_ENABLED` kapcsoló mögött, amely alapból ki van kapcsolva, így élesben semmi nem változik, amíg Attila be nem kapcsolja.
- [x] [JÓVÁHAGYÁS] Pro 1/5: előfizetési állapot és jogosultság. Új tábla az előfizetéshez (csak hozzáadó migráció: felhasználó, csomag, állapot, próba vége, időszak vége, Stripe-azonosítók), egy `has_pro(user)` függvény és a Pro funkciók zárolása a `PRO_ENABLED` kapcsoló mögött. Kikapcsolt kapcsolónál mindenki mindent elér, ahogy most. Tesztek mindkét állásra. (#78, 2026-12-19)
- [x] [JÓVÁHAGYÁS] Pro 2/5: Stripe Checkout és ügyfélportál tesztmódban. Árazási oldal a fenti szövegezéssel, havi és éves választással, előfizetés indítása és kezelése. A Stripe-kulcsok környezeti változóból jönnek; ha hiányoznak, a fizetés gomb nem jelenik meg, és semmi nem törik el. Tesztek a Stripe hívásainak helyettesítésével, valódi kulcs nélkül. (#80, 2026-12-19)
- [x] [JÓVÁHAGYÁS] Pro 3/5: Stripe webhook (előfizetés létrejötte, megújulás, sikertelen fizetés, lemondás) aláírás-ellenőrzéssel és ismételt kézbesítésre is helyes működéssel; a próbaidő lejárata. Tesztek minta-eseményekkel. (#81, 2026-12-19)
- [x] [JÓVÁHAGYÁS] Pro 4/5: automatikus, NAV-kompatibilis számla minden sikeres fizetés után a Számlázz.hu Számla Agent API-jával (Attila választása, 2026-12-19). A sikeres fizetésről szóló Stripe-értesítés indítja; ugyanarra a fizetésre csak egy számla készülhet, ismételt értesítésnél sem. A Számlázz.hu-kulcs környezeti változóból jön; ha hiányzik, a számla nem készül el, a fizetés ettől nem bukik, és naplóbejegyzés jelzi. Tesztek a Számlázz.hu hívásainak helyettesítésével, valódi kulcs nélkül. (2026-12-19)
- [ ] [BLOKKOLT: Attila jóváhagyja a jogi szöveget; élesítéshez Stripe éles kulcsok és a Számlázz.hu-kulcs] Pro 5/5: ÁSZF, adatkezelési tájékoztató és árazási oldal véglegesítése, majd élesítés a `PRO_ENABLED` bekapcsolásával.
