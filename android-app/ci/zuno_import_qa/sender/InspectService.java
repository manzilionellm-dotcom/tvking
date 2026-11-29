package test.zuno.sender;

import android.accessibilityservice.AccessibilityService;
import android.view.accessibility.AccessibilityEvent;

/** Active les libellés Flutter sur l'émulateur de qualification, sans toucher à ZUNO. */
public final class InspectService extends AccessibilityService {
    @Override public void onAccessibilityEvent(AccessibilityEvent event) {}
    @Override public void onInterrupt() {}
}
