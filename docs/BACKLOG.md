# Backlog – éjszakai fejlesztés

Ezt a listát az éjszakai felhős fejlesztő agent olvassa. Mindig a legfelső nyitott (`- [ ]`) tételt veszi elő, amely nincs `[BLOKKOLT]` jelöléssel. A sorrendet és a tételeket Attila bármikor átírhatja.

Jelölések:
- `[JÓVÁHAGYÁS]` – a PR nem mergelődik automatikusan, Attila hagyja jóvá (migráció, fizetés, jogosultság, törlés, éles környezeti változó).
- `[BLOKKOLT: ok]` – külső feltételre vár, az agent kihagyja.
- Kész tételnél az agent `- [x]`-re állítja, és mögé írja a PR számát és a dátumot.

## Nyitott

Karbantartási sáv a ROADMAP szerint. A `CLAUDE.md` szabályai (természetes magyar szövegezés, akadálymentesség, eval prompt-változáskor, valódi Garmin-fiók tilalma) minden tételre érvényesek.

- [x] A pandas `Timedelta` elavulási figyelmeztetésének javítása (`goal_advice.py` 316. sor és a tesztek): kifejezett egység, hogy egy NumPy-frissítés ne törje el. A pytest figyelmeztetések száma csökkenjen. (#71, 2026-12-18)
- [x] Pulzuszóna-payloadok schema-drift ellenőrzése anonimizált, valós eszközfixture-ökkel (ROADMAP: Következő P1 finomítások). A fixture-ök a nyilvános garminconnect-válaszformát követik; saját eszközről vett anonim mentés Attilától jöhet. (2026-12-19)
- [ ] Zónaperc-részletlekérés, ha az aktivitás payloadja nem tartalmaz zónaperceket (ROADMAP: Ismert korlátok).
- [ ] [JÓVÁHAGYÁS] [BLOKKOLT: Attila döntése] Pro előfizetés és fizetés (2 990 Ft/hó vagy 29 900 Ft/év, 14 napos próba).
