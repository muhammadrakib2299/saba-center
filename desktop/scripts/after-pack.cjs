"use strict";
/**
 * The packaged program's Electron fuses, flipped before the installer is made (2026-11-25,
 * install review, installer A12 and startup A7), as the clients' program's are (H-61, D225).
 * The code below this comment is `client-desktop/scripts/after-pack.cjs`'s, line for line, and
 * a test holds the two together.
 *
 * - `RunAsNode` off: `ELECTRON_RUN_AS_NODE` cannot turn Saba Center into a plain Node that runs
 *   whatever it is given.
 * - `EnableNodeOptionsEnvironmentVariable` and `EnableNodeCliInspectArguments` off: no
 *   `NODE_OPTIONS`, no `--inspect` -- nothing on the PC can load code into its Node or open
 *   Node's inspector on it. Chromium's own `--remote-debugging-port` and `--remote-debugging-pipe`
 *   are no fuse's: the window takes them off its command line as it starts (`guard.cjs`).
 * - `OnlyLoadAppFromAsar` on: it runs its own `app.asar` and nothing put beside it, so the app
 *   is packed into one (`asar` in `package.json`).
 * - `EnableCookieEncryption` on: the cookies, the kept sign-in's among them (D208), are kept
 *   encrypted for this Windows user. One an earlier build wrote is still read, and encrypted
 *   when it is next written, so a kept sign-in outlives the update. There is no way back: with
 *   the fuse off again, the cookies it encrypted could not be read, and everybody would sign in
 *   anew.
 * - `GrantFileProtocolExtraPrivileges` off: its pages come from its own server and from
 *   `data:`, never `file://`.
 *
 * Checking the asar's integrity at start (`EnableEmbeddedAsarIntegrityValidation`) waits for
 * code signing (H-60): without a signature, whoever can change the asar can change the hash too.
 */

const path = require("node:path");
const { flipFuses, FuseV1Options, FuseVersion } = require("@electron/fuses");

module.exports = async function afterPack(context) {
  const name = context.packager.appInfo.productFilename;
  const executable =
    context.electronPlatformName === "win32"
      ? path.join(context.appOutDir, `${name}.exe`)
      : context.electronPlatformName === "darwin"
        ? path.join(context.appOutDir, `${name}.app`)
        : path.join(context.appOutDir, context.packager.executableName);
  await flipFuses(executable, {
    version: FuseVersion.V1,
    resetAdHocDarwinSignature: context.electronPlatformName === "darwin",
    [FuseV1Options.RunAsNode]: false,
    [FuseV1Options.EnableCookieEncryption]: true,
    [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
    [FuseV1Options.EnableNodeCliInspectArguments]: false,
    [FuseV1Options.OnlyLoadAppFromAsar]: true,
    [FuseV1Options.GrantFileProtocolExtraPrivileges]: false,
  });
};
