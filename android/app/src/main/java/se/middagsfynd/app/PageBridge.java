package se.middagsfynd.app;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.webkit.WebView;

import androidx.webkit.JavaScriptReplyProxy;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.Set;

/**
 * Det webbappen kan be telefonen om: dela inköpslistan och slå på påminnelsen.
 * Finns som window.MiddagsfyndApp, bara på våra egna adresser. På en gammal WebView finns den inte,
 * och då visar webbappen inte knapparna.
 */
final class PageBridge {

    static final int ASK_NOTIFY = 2;
    private static final int MAX_TEXT = 20000;

    private final Activity activity;
    private JavaScriptReplyProxy page;

    PageBridge(Activity activity) {
        this.activity = activity;
    }

    void attach(WebView web, Set<String> origins) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return;
        WebViewCompat.addWebMessageListener(web, "MiddagsfyndApp", origins,
                (view, message, origin, mainFrame, reply) -> {
                    if (!mainFrame || message.getData() == null) return;
                    page = reply;
                    try {
                        handle(new JSONObject(message.getData()));
                    } catch (JSONException ignored) {
                        // Okänt meddelande: gör ingenting.
                    }
                });
    }

    private void handle(JSONObject m) {
        switch (m.optString("gor")) {
            case "dela":
                share(m.optString("text"));
                break;
            case "paminn":
                remind(m.optBoolean("pa"));
                break;
            case "installningar":
                openSettings();
                break;
            default:
                tell(false);
        }
    }

    private void share(String text) {
        if (text.isEmpty()) return;
        Intent send = new Intent(Intent.ACTION_SEND).setType("text/plain")
                .putExtra(Intent.EXTRA_TEXT, text.length() > MAX_TEXT ? text.substring(0, MAX_TEXT) : text);
        try {
            activity.startActivity(Intent.createChooser(send, activity.getString(R.string.share_title)));
        } catch (ActivityNotFoundException ignored) {
            // Ingen app kan ta emot text.
        }
    }

    private void remind(boolean on) {
        WeekReminder.set(activity, on);
        if (on && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && activity.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            activity.requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, ASK_NOTIFY);
        } else {
            tell(true);
        }
    }

    private void openSettings() {
        Intent i = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, activity.getPackageName())
                : new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        Uri.fromParts("package", activity.getPackageName(), null));
        try {
            activity.startActivity(i);
        } catch (ActivityNotFoundException ignored) {
            // Telefonen saknar sidan.
        }
    }

    /** Talar om för webbappen hur påminnelsen står. svar = användaren har just valt. */
    void tell(boolean svar) {
        if (page == null) return;
        try {
            page.postMessage(new JSONObject()
                    .put("pa", WeekReminder.isOn(activity))
                    .put("far", WeekReminder.allowed(activity))
                    .put("svar", svar).toString());
        } catch (JSONException | IllegalStateException ignored) {
            // Sidan är borta.
        }
    }
}
