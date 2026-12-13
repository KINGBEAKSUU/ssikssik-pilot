# 2026-12-09 ATC menu and receive DBC sync

- Merge upstream cfb4b1606. ATC has a direct first-screen category; relocate supported settings without changing any parameter definition, default or saved key.
- Keep branch-specific Lab/ej controls and their remaining menu entries; update schema assertions for this composed menu.
- Updated 2026-12-13. Use the shared MAP_LANE_COUNT for 0x363 on all models. Keep EV4 navigation receive fields in kia_ev4_navi_rx.dbc and load them only on the EV4 powertrain parser.
- Bus-specific EV4 DBCs remain observational, with no new runtime control consumer or CAN transmitter.
