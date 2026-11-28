package seven.motion.audit;

import android.app.Instrumentation;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.view.accessibility.AccessibilityWindowInfo;
import android.app.UiAutomation;
import android.graphics.Rect;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.os.Bundle;
import android.util.Xml;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import org.xmlpull.v1.XmlSerializer;

/** Capture accessibility nodes without UiAutomator CLI startup time on each sample. */
public final class UiSnapshot extends Instrumentation {
    @Override public void onCreate(Bundle args) { super.onCreate(args); start(); }

    @Override public void onStart() {
        super.onStart();
        UiAutomation automation = getUiAutomation();
        AccessibilityServiceInfo info = automation.getServiceInfo();
        info.flags |= AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS | AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS;
        automation.setServiceInfo(info);
        try (LocalServerSocket server = new LocalServerSocket("seven_motion_qa_tree")) {
            for (;;) {
                try (LocalSocket client = server.accept()) {
                    AccessibilityNodeInfo root = automation.getRootInActiveWindow();
                    if (root != null) {
                        try (OutputStream stream = client.getOutputStream()) {
                            XmlSerializer xml = Xml.newSerializer();
                            xml.setOutput(stream, StandardCharsets.UTF_8.name());
                            xml.startDocument("UTF-8", true);
                            xml.startTag(null, "hierarchy");
                            writeNode(xml,root);
                            for (AccessibilityWindowInfo w: automation.getWindows()) {
                                if (w.getType()==AccessibilityWindowInfo.TYPE_INPUT_METHOD && w.getId()!=root.getWindowId()) {
                                    AccessibilityNodeInfo keys = w.getRoot();
                                    if(keys != null) { writeNode(xml,keys); keys.recycle(); }
                                }
                            }
                            xml.endTag(null,"hierarchy");
                            xml.endDocument();
                        }
                        root.recycle();
                    }
                } catch (Exception interruptedSnapshot) {
                    // Window transitions may invalidate a single accessibility node.
                }
            }
        } catch (Exception stop) { finish(1,new Bundle()); }
    }

    private static String value(CharSequence text) {
        return text == null ? "" : text.toString().replaceAll("[\\x00-\\x08\\x0B\\x0C\\x0E-\\x1F]", "");
    }

    private static void writeNode(XmlSerializer xml, AccessibilityNodeInfo node) throws Exception {
        xml.startTag(null,"node");
        Rect bounds = new Rect();
        node.getBoundsInScreen(bounds);
        xml.attribute(null,"bounds","["+bounds.left+","+bounds.top+"]["+bounds.right+","+bounds.bottom+"]");
        xml.attribute(null,"text",value(node.getText()));
        xml.attribute(null,"content-desc",value(node.getContentDescription()));
        xml.attribute(null,"package",value(node.getPackageName()));
        xml.attribute(null,"class",value(node.getClassName()));
        xml.attribute(null,"resource-id",value(node.getViewIdResourceName()));
        xml.attribute(null,"password",Boolean.toString(node.isPassword()));
        xml.attribute(null,"enabled",Boolean.toString(node.isEnabled()));
        xml.attribute(null,"clickable",Boolean.toString(node.isClickable()));
        xml.attribute(null,"focused",Boolean.toString(node.isFocused()));
        xml.attribute(null,"scrollable",Boolean.toString(node.isScrollable()));
        for (int i=0;i<node.getChildCount();i++) {
            AccessibilityNodeInfo child = node.getChild(i);
            if (child != null) {
                if(child.isVisibleToUser()) writeNode(xml,child);
                child.recycle();
            }
        }
        xml.endTag(null,"node");
    }
}
