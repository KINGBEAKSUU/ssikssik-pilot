The isolated internal policies use unmodified pinned tinygrad source archives:

- **Cheddar** (`models/driving_supercombo.onnx` -> `driving_tinygrad.pkl`):
  `ec91b74b5b6b0fc924b72d3f27689679ca2438b9`, the revision pinned by upstream
  openpilot's Cheddar merge.
- **Scarab** (`models/scarab.onnx` -> `scarab_tinygrad.pkl`):
  `9ae5c0bd3d41b172e156ad3298b7be17d9321afe`, the revision pinned by upstream
  openpilot's Scarab merge.

`cheddar_runtime.py` verifies each archive's SHA-256 before extracting it into
its own revision-named directory inside the ignored model build directory
(`.cheddar-runtime/tinygrad-<revision>`). Each archive includes tinygrad's MIT
license and upstream sources.

The compiler and internal policy worker select the matching runtime before
importing tinygrad. CD210 (`models/driving_cd210.onnx` ->
`driving_cd210_tinygrad.pkl`), driver monitoring and legacy external-model
compilation continue to use `tinygrad_repo`; downloaded external models retain
their own runtime pins. This keeps serialized artifacts and runtime APIs paired
without replacing the runtime used by unrelated inference processes.

The boot-frozen internal selection supports CD210 (default), Cheddar and Scarab.
Saved choices apply at the next real boot and do not change recovery within an
active boot.
