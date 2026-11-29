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
import java.io.ByteArrayOutputStream;
import java.io.InputStreamReader;
import java.io.BufferedReader;
import org.json.JSONObject;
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
                    String request=new BufferedReader(new InputStreamReader(client.getInputStream(),StandardCharsets.UTF_8)).readLine();
                    if (request!=null && request.startsWith("{")) {
                        JSONObject action=new JSONObject(request);
                        if ("fixture-clipboard".equals(action.optString("op"))) {
                            String value=action.optString("content");
                            if (value.length()>120 || !value.matches("[A-Za-z0-9:/?.=\\-]+")) throw new IllegalArgumentException("Invalid test value");
                            android.content.ClipboardManager manager=(android.content.ClipboardManager)
                                getContext().getSystemService(android.content.Context.CLIPBOARD_SERVICE);
                            manager.setPrimaryClip(android.content.ClipData.newPlainText("catalogue de test",value));
                            client.getOutputStream().write("OK".getBytes(StandardCharsets.UTF_8));
                            client.getOutputStream().flush();
                            continue;
                        }
                        boolean ok=false;
                        for(AccessibilityWindowInfo window: automation.getWindows()) {
                            AccessibilityNodeInfo node=window.getRoot();
                            if(node!=null) {
                                ok=act(node,action);
                                node.recycle();
                                if(ok)break;
                            }
                        }
                        OutputStream reply=client.getOutputStream();
                        reply.write((ok?"OK":"NO").getBytes(StandardCharsets.UTF_8));
                        reply.flush();
                        continue;
                    }
                    try (OutputStream stream=client.getOutputStream()) {
                        stream.write("<hierarchy>".getBytes(StandardCharsets.UTF_8));
                        AccessibilityNodeInfo active=automation.getRootInActiveWindow();
                        int activeId=active==null?-1:active.getWindowId();
                        writeCompleteWindow(stream,active);
                        try {
                            for (AccessibilityWindowInfo window : automation.getWindows()) {
                                if (window.getId()!=activeId) writeCompleteWindow(stream,window.getRoot());
                            }
                        } catch (RuntimeException transition) {
                            // A transient overlay can disappear after the active window was captured.
                        }
                        stream.write("</hierarchy>".getBytes(StandardCharsets.UTF_8));
                        stream.flush();
                    }
                } catch (Exception interruptedSnapshot) {
                    // Window transitions may invalidate a single accessibility node.
                }
            }
        } catch (Exception stop) { finish(1,new Bundle()); }
    }

    private static void writeCompleteWindow(OutputStream out,AccessibilityNodeInfo node) throws java.io.IOException {
        if(node==null)return;
        ByteArrayOutputStream block=new ByteArrayOutputStream();
        try {
            XmlSerializer xml=Xml.newSerializer();
            xml.setOutput(block,StandardCharsets.UTF_8.name());
            writeNode(xml,node);xml.flush();
        } catch (Exception staleWindow) {
            return;
        } finally {
            node.recycle();
        }
        block.writeTo(out);
    }

    private static boolean act(AccessibilityNodeInfo n, JSONObject request) throws Exception {
        Rect b=new Rect(); n.getBoundsInScreen(b);
        String op=request.getString("op");
        boolean same=n.isVisibleToUser() && n.isEnabled() && value(n.getPackageName()).equals(request.getString("pkg"))
            && value(n.getClassName()).equals(request.getString("widget"));
        if(same && request.optString("label").length()>0)
            same=value(n.getText()).equals(request.getString("label")) || value(n.getContentDescription()).equals(request.getString("label"));
        if(same && request.optString("label").length()==0)
            same=b.contains(request.getInt("x"),request.getInt("y"));
        if(same) {
            if (op.equals("set")) {
                Bundle args=new Bundle();
                args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,request.getString("content"));
                if(n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT,args))return true;
            } else if(n.performAction(AccessibilityNodeInfo.ACTION_CLICK))return true;
        }
        for(int i=0;i<n.getChildCount();i++) {
            AccessibilityNodeInfo child=n.getChild(i);if(child==null)continue;
            boolean handled=act(child,request);
            child.recycle();
            if(handled)return true;
        }
        return false;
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

