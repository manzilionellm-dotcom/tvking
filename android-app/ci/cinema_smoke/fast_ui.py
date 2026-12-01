"""Capture l'arbre Android sans attendre l'arrêt du compteur du lecteur."""
import base64
import os
import pathlib
import re
import subprocess
import tempfile
import zipfile


PACKAGE = 'test.cinema.snapshot'
JAVA = r"""
package test.cinema.snapshot;

import android.app.Instrumentation;
import android.app.UiAutomation;
import android.content.Context;
import android.graphics.Rect;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Base64;
import android.util.Xml;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import org.xmlpull.v1.XmlSerializer;

public class Snapshot extends Instrumentation {
    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        start();
    }

    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            UiAutomation automation = getUiAutomation();
            AccessibilityNodeInfo root = null;
            long deadline = SystemClock.uptimeMillis() + 3000;
            // Le compteur du film change plusieurs fois par seconde.
            // waitForIdle() attendrait sa disparition avec les commandes.
            while (root == null && SystemClock.uptimeMillis() < deadline) {
                root = automation.getRootInActiveWindow();
                // La connexion active les sémantiques Flutter. Un simple
                // FrameLayout vide n'est pas encore une capture utilisable.
                if (root != null && !hasUsefulContent(root)) {
                    root.recycle();
                    root = null;
                }
                if (root == null) SystemClock.sleep(50);
            }
            if (root == null) throw new IllegalStateException("No active UI root");
            StringWriter output = new StringWriter();
            XmlSerializer xml = Xml.newSerializer();
            xml.setOutput(output);
            xml.startDocument("UTF-8", true);
            xml.startTag("", "hierarchy");
            WindowManager manager = (WindowManager) getContext()
                .getSystemService(Context.WINDOW_SERVICE);
            xml.attribute("", "rotation",
                String.valueOf(manager.getDefaultDisplay().getRotation()));
            writeNode(xml, root, 0);
            xml.endTag("", "hierarchy");
            xml.endDocument();
            root.recycle();
            result.putString("xmlBase64", Base64.encodeToString(
                output.toString().getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP));
            finish(-1, result);
        } catch (Exception error) {
            result.putString("snapshotError", error.toString());
            finish(1, result);
        }
    }

    private static String text(CharSequence value) {
        return value == null ? "" : value.toString();
    }

    private static boolean hasUsefulContent(AccessibilityNodeInfo node) {
        if (!node.isVisibleToUser()) return false;
        if (text(node.getText()).length() > 0 ||
            text(node.getContentDescription()).length() > 0 ||
            "android.widget.SeekBar".equals(text(node.getClassName()))) return true;
        for (int i = 0; i < node.getChildCount(); i++) {
            AccessibilityNodeInfo child = node.getChild(i);
            if (child != null) {
                boolean useful = hasUsefulContent(child);
                child.recycle();
                if (useful) return true;
            }
        }
        return false;
    }

    private static void writeNode(XmlSerializer xml, AccessibilityNodeInfo node,
                                  int index) throws Exception {
        if (!node.isVisibleToUser()) return;
        Rect bounds = new Rect();
        node.getBoundsInScreen(bounds);
        xml.startTag("", "node");
        xml.attribute("", "index", String.valueOf(index));
        xml.attribute("", "text", text(node.getText()));
        xml.attribute("", "content-desc", text(node.getContentDescription()));
        xml.attribute("", "class", text(node.getClassName()));
        xml.attribute("", "package", text(node.getPackageName()));
        xml.attribute("", "resource-id", text(node.getViewIdResourceName()));
        xml.attribute("", "clickable", String.valueOf(node.isClickable()));
        xml.attribute("", "enabled", String.valueOf(node.isEnabled()));
        xml.attribute("", "focusable", String.valueOf(node.isFocusable()));
        xml.attribute("", "focused", String.valueOf(node.isFocused()));
        xml.attribute("", "bounds", bounds.toShortString());
        for (int i = 0; i < node.getChildCount(); i++) {
            AccessibilityNodeInfo child = node.getChild(i);
            if (child != null) {
                writeNode(xml, child, i);
                child.recycle();
            }
        }
        xml.endTag("", "node");
    }
}
"""


def install(adb):
    """Installer uniquement l'instrumentation jetable, sans lancer d'Activity."""
    sdk = pathlib.Path(os.environ['ANDROID_HOME'])
    tools = max(sdk.glob('build-tools/*/apksigner'),
                key=lambda p: tuple(int(n) for n in re.findall(r'\d+', p.parent.name))).parent
    jar = max((p for p in sdk.glob('platforms/android-*/android.jar')
               if p.parent.name.split('-')[-1].isdigit()),
              key=lambda p: int(p.parent.name.split('-')[-1]))
    with tempfile.TemporaryDirectory() as work:
        root = pathlib.Path(work)

        def run(*cmd):
            subprocess.run([str(x) for x in cmd], cwd=root, check=True)

        (root / 'Snapshot.java').write_text(JAVA)
        (root / 'AndroidManifest.xml').write_text(
            '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
            f'package="{PACKAGE}"><uses-sdk android:minSdkVersion="24" '
            'android:targetSdkVersion="35"/><application/>'
            f'<instrumentation android:name=".Snapshot" android:targetPackage="{PACKAGE}"/>'
            '</manifest>')
        run('javac', '-source', '8', '-target', '8', '-cp', jar, '-d', root, 'Snapshot.java')
        run(tools / 'd8', '--lib', jar, '--min-api', '24', '--output', root,
            root / 'test/cinema/snapshot/Snapshot.class')
        run(tools / 'aapt', 'package', '-f', '-M', 'AndroidManifest.xml',
            '-I', jar, '-F', 'unsigned.apk')
        with zipfile.ZipFile(root / 'unsigned.apk', 'a') as archive:
            archive.write(root / 'classes.dex', 'classes.dex')
        run(tools / 'zipalign', '4', 'unsigned.apk', 'aligned.apk')
        run('keytool', '-genkeypair', '-alias', 'fixture', '-keystore', 'local.jks',
            '-storepass', 'localfixture', '-keypass', 'localfixture',
            '-dname', 'CN=Local disposable test', '-keyalg', 'RSA', '-validity', '1')
        run(tools / 'apksigner', 'sign', '--ks', 'local.jks', '--ks-pass',
            'pass:localfixture', '--out', 'snapshot.apk', 'aligned.apk')
        adb('install', str(root / 'snapshot.apk'))


def capture(adb):
    response = adb('shell', 'am', 'instrument', '-w',
                   PACKAGE + '/.Snapshot', timeout=12)
    if isinstance(response, bytes):
        response = response.decode('utf-8', errors='replace')
    match = re.search(r'^INSTRUMENTATION_RESULT: xmlBase64=(\S+)', response, re.M)
    if match is None:
        raise RuntimeError('UI snapshot failed: ' + response[-1500:])
    return base64.b64decode(match[1], validate=True)
