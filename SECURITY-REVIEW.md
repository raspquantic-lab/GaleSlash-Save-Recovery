# Application behavior and limits, version 1.1.0

The Windows x64 GUI runs with the current user's permissions. Its Scan and Repair button extracts a local bundled runtime to a random temporary directory and launches the bundled interpreter. The scanner checks process names for Crimson Desert, enumerates supported local save directories, creates a per-user lock, writes results and backups, and replaces affected save.save files. It does not load game code, contact a server or change antivirus settings. The embedded general-purpose runtime includes modules outside the recovery path.

The accepted format and stock slot capacity were checked against Steam build 3850. Parsing and integrity checks cannot prove that an arbitrary save is safe for the game to load. A structural success cannot verify in-game visibility or combat behavior. True absence of the item, conflicting IDs, unknown ownership and unsupported layouts have no automatic reconstruction. Storefront variants have not been verified in-game. Power loss, unavailable storage and hostile filesystem changes are not fully covered. Verified backups and receipts are retained under the user's account and can include personal paths.

Publisher review of application code and local fixtures. No third-party security certification or network monitoring claim is made.
