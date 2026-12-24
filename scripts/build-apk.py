#!/usr/bin/env python3
"""Build a real signed Android APK wrapping the generated NEXORA app.

Uses only the Android SDK command-line tools preinstalled on the free
GitHub Actions runner (aapt2, javac, d8, zipalign, apksigner). No Gradle
download, no paid service. The app is a full-screen WebView running the
self-contained HTML app from assets, with JS + DOM storage enabled so
localStorage data persists on the phone.
Usage: build-apk.py job.json out.apk workdir
"""
import json, os, shutil, struct, subprocess, sys, zlib

job = json.load(open(sys.argv[1], encoding='utf-8'))
out_apk, work = sys.argv[2], sys.argv[3]
html, title = job['html'], job.get('title') or 'تطبيق زافي'
# Independent identity per app: own package, version, icon color and
# signing key, so different apps install side by side with no conflict.
ident = job.get('identity') or {}
pkg = ident.get('package') or 'com.zafi.app'
vcode = int(ident.get('versionCode') or 1)
vname = str(ident.get('versionName') or '1.0')
label = str(ident.get('label') or title)[:40]
color = str(ident.get('color') or '#0f766e').lstrip('#')
rgb = tuple(int(color[i:i+2], 16) for i in (0, 2, 4)) if len(color) == 6 else (15, 118, 110)
pkg_path = pkg.replace('.', '/')
shutil.rmtree(work, ignore_errors=True)
os.makedirs(work + '/assets'); os.makedirs(work + '/res/values')
os.makedirs(work + '/res/drawable'); os.makedirs(work + '/src/' + pkg_path)
os.makedirs(work + '/classes')
open(work + '/assets/index.html', 'w', encoding='utf-8').write(html)

def esc(s): return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')
open(work + '/AndroidManifest.xml', 'w', encoding='utf-8').write(f'''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="{pkg}" android:versionCode="{vcode}" android:versionName="{vname}">
    <uses-sdk android:minSdkVersion="24" android:targetSdkVersion="34"/>
    <uses-permission android:name="android.permission.INTERNET"/>
    <application android:label="{esc(label)}" android:icon="@drawable/ic_launcher"
        android:theme="@android:style/Theme.Material.Light.NoActionBar"
        android:allowBackup="true" android:usesCleartextTraffic="true">
        <activity android:name=".MainActivity" android:exported="true"
            android:configChanges="orientation|screenSize|keyboardHidden">
            <intent-filter>
                <action android:name="android.intent.action.MAIN"/>
                <category android:name="android.intent.category.LAUNCHER"/>
            </intent-filter>
        </activity>
    </application>
</manifest>''')
open(work + '/src/' + pkg_path + '/MainActivity.java', 'w').write('\npackage ' + pkg + ';\n' + '''import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
public class MainActivity extends Activity {
    private WebView web;
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        web.setWebViewClient(new WebViewClient());
        setContentView(web);
        if (b == null) web.loadUrl("file:///android_asset/index.html");
        else web.restoreState(b);
    }
    @Override protected void onSaveInstanceState(Bundle b) {
        super.onSaveInstanceState(b); web.saveState(b);
    }
    @Override public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
}
''')
# Launcher icon: solid teal rounded square with white N, drawn as raw PNG.
def png_icon(path, size=192):
    raw = b''
    for y in range(size):
        row = bytearray()
        for x in range(size):
            # N shape: two stems + diagonal
            stem = size // 6
            in_n = (stem <= x < stem * 2 or size - stem * 2 <= x < size - stem
                    or abs(x - y) < stem // 2) and stem <= y < size - stem
            row += bytes((255, 255, 255, 255) if in_n else (*rgb, 255))
        raw += b'\x00' + bytes(row)
    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
    open(path, 'wb').write(png)
png_icon(work + '/res/drawable/ic_launcher.png')

sdk = os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT') or '/usr/local/lib/android/sdk'
build_tools = sorted(os.listdir(sdk + '/build-tools'))[-1]
bt = f'{sdk}/build-tools/{build_tools}'
platforms = sorted(os.listdir(sdk + '/platforms'))[-1]
android_jar = f'{sdk}/platforms/{platforms}/android.jar'
print('sdk', sdk, 'build-tools', build_tools, 'platform', platforms)

def run(*cmd, **kw):
    print('+', ' '.join(cmd)); subprocess.run(cmd, check=True, **kw)

run(f'{bt}/aapt2', 'compile', '--dir', work + '/res', '-o', work + '/res.zip')
run(f'{bt}/aapt2', 'link', '-o', work + '/base.apk', '-I', android_jar,
    '--manifest', work + '/AndroidManifest.xml', '-A', work + '/assets',
    '--java', work + '/src', work + '/res.zip')
java_files = []
for root, _, files in os.walk(work + '/src'):
    java_files += [os.path.join(root, f) for f in files if f.endswith('.java')]
run('javac', '-source', '8', '-target', '8', '-cp', android_jar,
    '-d', work + '/classes', *java_files)
class_files = []
for root, _, files in os.walk(work + '/classes'):
    class_files += [os.path.join(root, f) for f in files if f.endswith('.class')]
run(f'{bt}/d8', '--lib', android_jar, '--output', work, *class_files)
# Add classes.dex to the APK, align, sign with a generated key, verify.
import zipfile
with zipfile.ZipFile(work + '/base.apk', 'a', zipfile.ZIP_DEFLATED) as z:
    z.write(work + '/classes.dex', 'classes.dex')
run(f'{bt}/zipalign', '-f', '4', work + '/base.apk', work + '/aligned.apk')
# Sign with THIS app's own stored key when provided (same key on every
# rebuild of the same app, different key for every other app).
import base64
if ident.get('keyPkcs8'):
    open(work + '/key.pk8', 'wb').write(base64.b64decode(ident['keyPkcs8']))
    run('openssl', 'pkcs8', '-inform', 'DER', '-nocrypt', '-in', work + '/key.pk8',
        '-out', work + '/key.pem')
    run('openssl', 'req', '-new', '-x509', '-key', work + '/key.pem',
        '-out', work + '/cert.pem', '-days', '10000',
        '-subj', '/CN=' + pkg + '/O=ZAFI/C=EG')
    run(f'{bt}/apksigner', 'sign', '--key', work + '/key.pk8',
        '--cert', work + '/cert.pem', '--out', out_apk, work + '/aligned.apk')
else:
    run('keytool', '-genkeypair', '-keystore', work + '/key.jks', '-alias', pkg,
        '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000',
        '-storepass', 'zafi12345', '-keypass', 'zafi12345',
        '-dname', 'CN=' + pkg + ', O=ZAFI, C=EG')
    run(f'{bt}/apksigner', 'sign', '--ks', work + '/key.jks',
        '--ks-pass', 'pass:zafi12345', '--key-pass', 'pass:zafi12345',
        '--out', out_apk, work + '/aligned.apk')
run(f'{bt}/apksigner', 'verify', '--verbose', out_apk)
# Install/run sanity check before delivery: package, label, launcher
# activity, permissions, dex and assets must all be present.
badging = subprocess.run([f'{bt}/aapt2', 'dump', 'badging', out_apk],
    check=True, capture_output=True, text=True).stdout
print(badging)
assert f"package: name='{pkg}'" in badging, 'package mismatch'
assert 'launchable-activity' in badging, 'no launcher activity'
assert 'android.permission.INTERNET' in badging, 'internet permission missing'
with zipfile.ZipFile(out_apk) as z:
    names = z.namelist()
    assert 'classes.dex' in names and 'assets/index.html' in names, 'dex/assets missing'
    assert z.getinfo('assets/index.html').file_size > 1000, 'app html too small'
print('APK verified: package, launcher, permission, dex, assets OK')
print('APK built:', out_apk, os.path.getsize(out_apk), 'bytes')
