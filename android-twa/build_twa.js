'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');

const {
  AndroidSdkTools,
  Config,
  ConsoleLog,
  GradleWrapper,
  JarSigner,
  JdkHelper,
  KeyTool,
  TwaGenerator,
  TwaManifest,
} = require('@bubblewrap/core');
const { JdkInstaller } = require('@bubblewrap/cli/dist/lib/JdkInstaller');
const { AndroidSdkToolsInstaller } = require('@bubblewrap/cli/dist/lib/AndroidSdkToolsInstaller');
const { InquirerPrompt } = require('@bubblewrap/cli/dist/lib/Prompt');

const PROJECT_DIR = __dirname;
const MANIFEST_PATH = path.join(PROJECT_DIR, 'twa-manifest.json');
const ASSETLINKS_PATH = path.join(PROJECT_DIR, 'assetlinks.json');
const KEYSTORE_PATH = path.join(PROJECT_DIR, 'android.keystore');
const CREDENTIALS_PATH = path.join(PROJECT_DIR, 'keystore.credentials.txt');
const BUBBLEWRAP_HOME = path.join(os.homedir(), '.bubblewrap');
const CONFIG_PATH = path.join(BUBBLEWRAP_HOME, 'config.json');

const log = new ConsoleLog('dreamteam-twa');

// Non-interactive prompt extending Bubblewrap's InquirerPrompt (keeps downloadFile & progress helpers)
class AutoPrompt extends InquirerPrompt {
  async promptConfirm() { return true; }
  async promptInput(_msg, def) { return def || ''; }
  async promptPassword() { return ''; }
  async promptChoice(_msg, choices) { return (Array.isArray(choices) && choices[0]) ? choices[0] : ''; }
}
const autoPrompt = new AutoPrompt();

async function ensureToolchain() {
  fs.mkdirSync(BUBBLEWRAP_HOME, { recursive: true });

  let jdkPath = '';
  let androidSdkPath = '';

  if (fs.existsSync(CONFIG_PATH)) {
    try {
      const existing = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
      if (existing.jdkPath && fs.existsSync(existing.jdkPath)) {
        jdkPath = existing.jdkPath;
      }
      if (existing.androidSdkPath && fs.existsSync(existing.androidSdkPath)) {
        androidSdkPath = existing.androidSdkPath;
      }
    } catch (_) {}
  }

  if (!jdkPath) {
    const jdkInstallBase = path.join(BUBBLEWRAP_HOME, 'jdk');
    fs.mkdirSync(jdkInstallBase, { recursive: true });
    console.log('[1/6] Installing JDK 17 into', jdkInstallBase);
    const jdkInstaller = new JdkInstaller(process, autoPrompt);
    jdkPath = await jdkInstaller.install(jdkInstallBase);
    console.log('      JDK installed at:', jdkPath);
  } else {
    console.log('[1/6] Reusing existing JDK at:', jdkPath);
  }

  if (!androidSdkPath) {
    androidSdkPath = path.join(BUBBLEWRAP_HOME, 'android_sdk');
    fs.mkdirSync(androidSdkPath, { recursive: true });
    console.log('[2/6] Installing Android Command Line Tools into', androidSdkPath);
    const sdkInstaller = new AndroidSdkToolsInstaller(process, autoPrompt);
    await sdkInstaller.install(androidSdkPath);
    console.log('      Android SDK installed at:', androidSdkPath);
  } else {
    console.log('[2/6] Reusing existing Android SDK at:', androidSdkPath);
  }

  const config = new Config(jdkPath, androidSdkPath);
  await config.saveConfig(CONFIG_PATH);

  // Ensure JDK bin & Android SDK are on PATH for keytool, jarsigner, and Gradle on Windows
  const jdkBin = path.join(jdkPath, 'bin');
  const currentPath = process.env.PATH || process.env.Path || '';
  if (!currentPath.toLowerCase().includes(jdkBin.toLowerCase())) {
    const newPath = `${jdkBin}${path.delimiter}${currentPath}`;
    process.env.PATH = newPath;
    process.env.Path = newPath;
  }
  process.env.JAVA_HOME = jdkPath;
  process.env.ANDROID_HOME = androidSdkPath;
  process.env.ANDROID_SDK_ROOT = androidSdkPath;

  const jdkHelper = new JdkHelper(process, config);
  const androidSdkTools = await AndroidSdkTools.create(process, config, jdkHelper, log);

  if (!(await androidSdkTools.checkBuildTools())) {
    console.log('[2/6] Installing Android Build Tools...');
    await androidSdkTools.installBuildTools();
  }

  return { config, jdkHelper, androidSdkTools };
}

function loadOrCreatePasswords() {
  if (process.env.BUBBLEWRAP_KEYSTORE_PASSWORD && process.env.BUBBLEWRAP_KEY_PASSWORD) {
    return {
      keystorePassword: process.env.BUBBLEWRAP_KEYSTORE_PASSWORD,
      keyPassword: process.env.BUBBLEWRAP_KEY_PASSWORD,
    };
  }
  if (fs.existsSync(CREDENTIALS_PATH)) {
    const txt = fs.readFileSync(CREDENTIALS_PATH, 'utf8');
    const ksMatch = txt.match(/KEYSTORE_PASSWORD=(.+)/);
    const kMatch = txt.match(/KEY_PASSWORD=(.+)/);
    if (ksMatch && kMatch) {
      return {
        keystorePassword: ksMatch[1].trim(),
        keyPassword: kMatch[1].trim(),
      };
    }
  }
  const pass = 'DT2026-' + crypto.randomBytes(6).toString('hex');
  fs.writeFileSync(
    CREDENTIALS_PATH,
    `# Keep this file and android.keystore safe for future app updates!\nALIAS=dreamteam\nKEYSTORE_PASSWORD=${pass}\nKEY_PASSWORD=${pass}\n`,
    'utf8'
  );
  return { keystorePassword: pass, keyPassword: pass };
}

async function ensureKeystore(jdkHelper, passwords) {
  const keyTool = new KeyTool(jdkHelper, log);
  const keyOpts = {
    path: KEYSTORE_PATH,
    alias: 'dreamteam',
    password: passwords.keystorePassword,
    keypassword: passwords.keyPassword,
  };

  if (!fs.existsSync(KEYSTORE_PATH)) {
    console.log('[3/6] Generating signing keystore:', KEYSTORE_PATH);
    await keyTool.createSigningKey(
      {
        ...keyOpts,
        fullName: 'Dream Team 2026',
        organizationalUnit: 'Mobile',
        organization: 'Dream Team',
        country: 'TH',
      },
      false
    );
  } else {
    console.log('[3/6] Reusing existing signing keystore:', KEYSTORE_PATH);
  }

  const info = await keyTool.keyInfo(keyOpts);
  const sha256 = info.fingerprints.get('SHA256') || info.fingerprints.get('SHA-256');
  if (!sha256) {
    throw new Error('Could not extract SHA-256 fingerprint from android.keystore');
  }
  console.log('      SHA-256 Fingerprint:', sha256);
  return { keyTool, sha256 };
}

function syncAssetLinksAndManifest(sha256) {
  let fingerprints = [sha256];
  if (fs.existsSync(ASSETLINKS_PATH)) {
    try {
      const existing = JSON.parse(fs.readFileSync(ASSETLINKS_PATH, 'utf8'));
      const existingFps = existing?.[0]?.target?.sha256_cert_fingerprints;
      if (Array.isArray(existingFps)) {
        for (const fp of existingFps) {
          if (fp && !fingerprints.includes(fp)) {
            fingerprints.push(fp);
          }
        }
      }
    } catch (_) {}
  }

  const assetlinks = [
    {
      relation: ['delegate_permission/common.handle_all_urls'],
      target: {
        namespace: 'android_app',
        package_name: 'dream.team',
        sha256_cert_fingerprints: fingerprints,
      },
    },
  ];
  fs.writeFileSync(ASSETLINKS_PATH, JSON.stringify(assetlinks, null, 2) + '\n', 'utf8');

  const manifestJson = JSON.parse(fs.readFileSync(MANIFEST_PATH, 'utf8'));
  manifestJson.fingerprints = fingerprints.map((fp, idx) => ({
    name: idx === 0 ? 'release' : `extra_${idx}`,
    value: fp,
  }));
  const vc = Number(manifestJson.appVersionCode) || 1;
  const baseStartPath = String(manifestJson.startUrl || '/dashboard').split('?')[0] || '/dashboard';
  manifestJson.startUrl = `${baseStartPath}?twa_vc=${vc}`;
  fs.writeFileSync(MANIFEST_PATH, JSON.stringify(manifestJson, null, 2) + '\n', 'utf8');
}

async function main() {
  process.chdir(PROJECT_DIR);

  const { jdkHelper, androidSdkTools } = await ensureToolchain();
  const passwords = loadOrCreatePasswords();
  const { sha256 } = await ensureKeystore(jdkHelper, passwords);

  syncAssetLinksAndManifest(sha256);

  console.log('[4/6] Generating Android TWA Gradle project from twa-manifest.json...');
  const twaManifest = await TwaManifest.fromFile(MANIFEST_PATH);
  const generator = new TwaGenerator();
  await generator.createTwaProject(PROJECT_DIR, twaManifest, log);

  // Save manifest checksum so `bubblewrap build` recognizes it as up to date
  const manifestRaw = fs.readFileSync(MANIFEST_PATH);
  const checksum = crypto.createHash('sha256').update(manifestRaw).digest('hex');
  fs.writeFileSync(path.join(PROJECT_DIR, 'manifest-checksum.txt'), checksum, 'utf8');

  console.log('[5/6] Building release APK via Gradle...');
  const gradleWrapper = new GradleWrapper(process, androidSdkTools, PROJECT_DIR);
  await gradleWrapper.assembleRelease();

  const unsignedApk = './app/build/outputs/apk/release/app-release-unsigned.apk';
  const alignedApk = './app-release-unsigned-aligned.apk';
  const signedApk = './app-release-signed.apk';

  await androidSdkTools.zipalignOnlyVerification(unsignedApk);
  fs.copyFileSync(unsignedApk, alignedApk);

  console.log('[6/6] Signing APK...');
  await androidSdkTools.apksigner(
    './android.keystore',
    `"${passwords.keystorePassword}"`,
    'dreamteam',
    `"${passwords.keyPassword}"`,
    alignedApk,
    signedApk
  );

  // Also build signed Play Store bundle (.aab)
  console.log('      Building & signing Play Store bundle (.aab)...');
  await gradleWrapper.bundleRelease();
  const unsignedAab = './app/build/outputs/bundle/release/app-release.aab';
  const signedAab = './app-release-bundle.aab';
  const jarSigner = new JarSigner(jdkHelper, log);
  await jarSigner.sign(
    { path: './android.keystore', alias: 'dreamteam' },
    `"${passwords.keystorePassword}"`,
    `"${passwords.keyPassword}"`,
    unsignedAab,
    signedAab
  );

  try {
    fs.unlinkSync(alignedApk);
  } catch (_) {}

  // Copy release AAB & store assets into dedicated upload folder: ../play-store-release/
  const releaseDir = path.resolve(PROJECT_DIR, '..', 'play-store-release');
  fs.mkdirSync(releaseDir, { recursive: true });
  const versionName = twaManifest.appVersionName || '1.0.0';
  const versionCode = twaManifest.appVersionCode || 1;
  const releaseAabName = `dreamteam-2027-v${versionName}-vc${versionCode}.aab`;
  const releaseAabPath = path.join(releaseDir, releaseAabName);
  fs.copyFileSync(signedAab, releaseAabPath);
  if (fs.existsSync(path.join(PROJECT_DIR, 'store_icon.png'))) {
    fs.copyFileSync(path.join(PROJECT_DIR, 'store_icon.png'), path.join(releaseDir, 'store_icon.png'));
  }
  if (fs.existsSync(ASSETLINKS_PATH)) {
    fs.copyFileSync(ASSETLINKS_PATH, path.join(releaseDir, 'assetlinks.json'));
  }

  const apkStat = fs.statSync(signedApk);
  const aabStat = fs.statSync(signedAab);
  console.log('\n=== BUILD SUCCESS ===');
  console.log(`APK: ${signedApk} (${(apkStat.size / 1024 / 1024).toFixed(2)} MB)`);
  console.log(`AAB: ${signedAab} (${(aabStat.size / 1024 / 1024).toFixed(2)} MB)`);
  console.log(`Play Store Folder: ${releaseAabPath}`);
  console.log(`SHA-256: ${sha256}`);
}

main().catch((err) => {
  console.error('BUILD FAILED:', err);
  process.exit(1);
});
