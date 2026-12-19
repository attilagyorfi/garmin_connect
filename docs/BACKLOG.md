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
- [ ] Anonimizáló mentőszkript a pulzuszóna-fixture-höz (Attila kérése, 2026-12-19): `scripts/capture_hr_zone_fixture.py`, amelyet Attila a saját gépén futtat a saját Garmin-munkamenetével. Csak olvas: egy megadott kardióaktivitás `get_activity_hr_in_timezones` válaszát kéri le, és a `tests/fixtures/hr_zone_payloads.json` formátumában írja ki, `anonymized_real_device_shape` eredettel. Az anonimizálás kiszűr minden azonosítót, időbélyeget, nevet és eszközadatot, a zónák szerkezete és a számok maradnak. A szkript a mentés előtt kiírja, mit hagyott meg, és semmit nem küld sehová. Tesztelés szintetikus válasszal; valódi fiókot az agent nem használ.
- [ ] [BLOKKOLT: Attila lefuttatja a mentőszkriptet, és a kimenetet a repóba teszi vagy átadja] Pulzuszóna-fixture saját, valós eszközről vett, anonimizált `get_activity_hr_in_timezones` válaszból, a fenti szkripttel.
- [x] Zónaperc-részletlekérés, ha az aktivitás payloadja nem tartalmaz zónaperceket (ROADMAP: Ismert korlátok). (#74, 2026-12-19)
- [ ] [JÓVÁHAGYÁS] [BLOKKOLT: Attila döntése] Pro előfizetés és fizetés (2 990 Ft/hó vagy 29 900 Ft/év, 14 napos próba).
