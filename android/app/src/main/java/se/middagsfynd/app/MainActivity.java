package se.middagsfynd.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.GeolocationPermissions;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.window.OnBackInvokedDispatcher;

import androidx.webkit.WebViewAssetLoader;

import java.util.HashSet;
import java.util.Set;

/**
 * Middagsfynd – visar webbappen i en WebView.
 *
 * Om SITE_URL är satt (gradle.properties: middagsfynd.siteUrl) hämtas veckans meny därifrån.
 * Utan nät, eller om SITE_URL är tom, visas den inbyggda kopian i assets/www/.
 * Den inbyggda kopian serveras från https://appassets.androidplatform.net så att
 * webbappens sparade inställningar (localStorage) fungerar som på webben.
 */
public class MainActivity extends Activity {

    private static final String LOCAL_URL = "https://appassets.androidplatform.net/assets/www/index.html";

    private WebView web;
    private UpdatePrompt updates;
    private PageBridge bridge;
    private WebViewAssetLoader assets;
    private boolean usingFallback = false;
    private boolean clearHistoryOnce = false;
    private static final int ASK_LOCATION = 1;
    private String geoOrigin;
    private GeolocationPermissions.Callback geoCallback;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        boolean night = (getResources().getConfiguration().uiMode
                & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        int bg = night ? Color.parseColor("#0f1411") : Color.WHITE;

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(bg);
        web = new WebView(this);
        web.setBackgroundColor(bg);
        root.addView(web, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(root);
        applyInsets(root, night);

        assets = new WebViewAssetLoader.Builder()
                .addPathHandler("/assets/", new WebViewAssetLoader.AssetsPathHandler(this))
                .build();

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return assets.shouldInterceptRequest(request.getUrl());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri u = request.getUrl();
                String host = u.getHost() == null ? "" : u.getHost();
                if (host.equals("appassets.androidplatform.net") || isSiteHost(host)) return false;
                openExternally(u);
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) showFallback(view);
            }

            /** Sajten svarar men med ett fel (t.ex. 404 eller 503): visa den inbyggda menyn i stället. */
            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
                if (request.isForMainFrame()) showFallback(view);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                // Annars leder tillbaka-knappen till felsidan. Bara en gång: onPageFinished anropas även
                // vid history.pushState, som webbappen använder för att tillbaka ska stänga listor.
                if (clearHistoryOnce && url.startsWith(usingFallback ? LOCAL_URL : BuildConfig.SITE_URL)) {
                    clearHistoryOnce = false;
                    view.clearHistory();
                }
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onGeolocationPermissionsShowPrompt(String origin, GeolocationPermissions.Callback callback) {
                String host = Uri.parse(origin).getHost();
                if (host == null || !(host.equals("appassets.androidplatform.net") || isSiteHost(host))) {
                    callback.invoke(origin, false, false);
                } else if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)
                        == PackageManager.PERMISSION_GRANTED) {
                    callback.invoke(origin, true, false);
                } else {
                    geoOrigin = origin;
                    geoCallback = callback;
                    requestPermissions(new String[]{Manifest.permission.ACCESS_COARSE_LOCATION}, ASK_LOCATION);
                }
            }
        });

        Set<String> origins = new HashSet<>();
        origins.add("https://appassets.androidplatform.net");
        if (!BuildConfig.SITE_URL.isEmpty()) origins.add("https://" + Uri.parse(BuildConfig.SITE_URL).getHost());
        bridge = new PageBridge(this);
        bridge.attach(web, origins);

        // Android 13+ (och alltid från Android 16): tillbaka-knappen går bakåt i appen först.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, () -> {
                        if (web.canGoBack()) web.goBack(); else finish();
                    });
        }

        updates = new UpdatePrompt(this);
        if (savedInstanceState == null) updates.check();

        if (savedInstanceState != null) {
            web.restoreState(savedInstanceState);
        } else {
            loadMenu();
        }
    }

    private void loadMenu() {
        String site = BuildConfig.SITE_URL;
        usingFallback = site == null || site.isEmpty();
        web.loadUrl(usingFallback ? LOCAL_URL : site);
    }

    /** Tryck på aviseringen när appen redan är igång: hämta den nya veckan. */
    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (intent.getBooleanExtra(WeekReminder.EXTRA_OPEN, false)) {
            clearHistoryOnce = true;
            loadMenu();
        }
    }

    @Override
    protected void onStart() {
        super.onStart();
        WeekReminder.opened(this);
        bridge.tell(false); // aviseringar kan ha slagits på eller av i telefonens inställningar
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode == ASK_LOCATION && geoCallback != null) {
            boolean ok = results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED;
            geoCallback.invoke(geoOrigin, ok, false);
            geoCallback = null;
        }
        if (requestCode == PageBridge.ASK_NOTIFY) bridge.tell(true);
    }

    private void showFallback(WebView view) {
        if (usingFallback) return;
        usingFallback = true;
        clearHistoryOnce = true;
        view.loadUrl(LOCAL_URL);
    }

    private boolean isSiteHost(String host) {
        String site = BuildConfig.SITE_URL;
        if (site == null || site.isEmpty()) return false;
        String siteHost = Uri.parse(site).getHost();
        return siteHost != null && siteHost.equalsIgnoreCase(host);
    }

    private void openExternally(Uri u) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u));
        } catch (ActivityNotFoundException ignored) {
            // Ingen app kan öppna länken – gör ingenting.
        }
    }

    /** Android 15+ ritar appen bakom status- och navigationsfältet; lägg till marginal så inget döljs. */
    private void applyInsets(View root, boolean night) {
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int top, bottom, left, right;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                android.graphics.Insets bars = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                top = bars.top; bottom = bars.bottom; left = bars.left; right = bars.right;
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
                left = insets.getSystemWindowInsetLeft();
                right = insets.getSystemWindowInsetRight();
            }
            v.setPadding(left, top, right, bottom);
            return insets;
        });
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && !night) {
            WindowInsetsController c = getWindow().getInsetsController();
            if (c != null) {
                int light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                c.setSystemBarsAppearance(light, light);
            }
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        web.saveState(outState);
    }

    @SuppressWarnings("deprecation")
    @Override
    public void onBackPressed() {
        if (web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        if (!isChangingConfigurations()) updates.finishIfReady();
    }

    @Override
    protected void onDestroy() {
        updates.close();
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
