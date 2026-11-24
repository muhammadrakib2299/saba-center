"use strict";
/**
 * H-61: the packaged program's Electron fuses, flipped before the installer is made.
 *
 * - `RunAsNode` off: `ELECTRON_RUN_AS_NODE` cannot turn the program into a plain Node that runs
 *   whatever it is given.
 * - `EnableNodeOptionsEnvironmentVariable` and `EnableNodeCliInspectArguments` off: no
 *   `NODE_OPTIONS`, no `--inspect` -- nothing on the PC can load code into it or attach to it.
 * - `OnlyLoadAppFromAsar` on: it runs its own `app.asar` and nothing put beside it.
 * - `EnableCookieEncryption` on; `GrantFileProtocolExtraPrivileges` off: its pages come from
 *   `app://ui`, never `file://`.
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
