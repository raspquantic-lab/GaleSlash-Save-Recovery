# Application behavior and limits, version 1.2.0

The Windows x64 GUI launches its embedded interpreter, checks that the game is closed, and reads recognized save slot directories under local AppData. It writes only to its own temporary, log and copy directories. The copy-only scanner never calls Windows file replacement on game slots. It archives the unmodified source and verifies the separate reconstructed copy after encoding. Each slot is an independent input. The original pair is archived without alteration. When the program issues a new item number, it updates the counter in the output lobby, authenticates and reopens both files, and records their checksums. The two output files must travel together. Exports contain private game data and should be kept local.

Native record construction is gated on the tested item and socket schema. Testing covers serialized data on Steam 3850. Field visibility, weapon switching and combat require in-game validation. Recognizing storefront directory names does not establish format compatibility.

The scanner needs no external network connection or elevation. The included runtime can contain modules unused by the recovery path. This is a source review and fixture validation, not a third-party security certification.
