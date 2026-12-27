package com.donexto.app;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.ContentResolver;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Contenedor nativo ligero de Donexto.
 * - Abre https://app.donexto.com a pantalla completa en el WebView del sistema
 *   (sin barra de navegador y sin Google Play Services: funciona en Huawei EMUI/HarmonyOS).
 * - Pide el permiso nativo POST_NOTIFICATIONS (Android 13+).
 * - Expone el puente JS window.DonextoAndroid y los deep links
 *   donexto://notificaciones/ajustes y donexto://notificaciones/permiso.
 * No activa push: solo permisos, canal de sonido y acceso a los ajustes.
 */
public class MainActivity extends Activity {

    static final String APP_URL = "https://app.donexto.com/";
    static final String APP_HOST = "app.donexto.com";
    private static final int REQ_NOTIFICATIONS = 4101;
    private static final int REQ_FILE = 4102;
    private static final String PREFS = "donexto_nativo";
    private static final String KEY_ASKED = "permiso_notificaciones_pedido";
    // Android no permite cambiar el sonido de un canal ya creado.
    // Si cambia el tono, se usa un ID nuevo y se elimina el canal anterior.
    static final String NOTIFICATION_CHANNEL_ID = "donexto_alerts_cristal_v1";
    private static final String NOTIFICATION_CHANNEL_PREFIX = "donexto_alerts_";

    private WebView webView;
    private View offlineView;
    private ValueCallback<Uri[]> fileCallback;
    private volatile String currentUrl = APP_URL;
    private boolean mainFrameFailed = false;
    private MediaPlayer alertPlayer;
    private volatile boolean destroyed = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        createNotificationChannel();

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(getColor(R.color.donexto_background));

        webView = new WebView(this);
        webView.setBackgroundColor(getColor(R.color.donexto_background));
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        offlineView = buildOfflineView();
        offlineView.setVisibility(View.GONE);
        root.addView(offlineView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        setContentView(root);
        configureWebView();

        if (savedInstanceState != null) {
            webView.restoreState(savedInstanceState);
        } else {
            webView.loadUrl(APP_URL);
        }

        handleDeepLink(getIntent());
        askNotificationPermissionOnce();
    }

    private void configureWebView() {
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setSupportMultipleWindows(false);
        // Marca propia para que la web detecte el contenedor nativo.
        // Se quita "; wv" para que los proveedores de acceso no traten la vista como WebView incrustado.
        String ua = s.getUserAgentString();
        if (ua != null) {
            ua = ua.replace("; wv", "");
        }
        s.setUserAgentString((ua == null ? "" : ua) + " DonextoAndroid/" + versionName());

        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        cm.setAcceptThirdPartyCookies(webView, true);

        webView.addJavascriptInterface(new DonextoBridge(), "DonextoAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return handleUrl(request.getUrl());
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                currentUrl = url == null ? "" : url;
                mainFrameFailed = false;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                currentUrl = url == null ? "" : url;
                if (!mainFrameFailed) {
                    offlineView.setVisibility(View.GONE);
                    webView.setVisibility(View.VISIBLE);
                }
                CookieManager.getInstance().flush();
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    mainFrameFailed = true;
                    webView.setVisibility(View.GONE);
                    offlineView.setVisibility(View.VISIBLE);
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (fileCallback != null) {
                    fileCallback.onReceiveValue(null);
                }
                fileCallback = callback;
                try {
                    startActivityForResult(params.createIntent(), REQ_FILE);
                    return true;
                } catch (ActivityNotFoundException e) {
                    fileCallback = null;
                    callback.onReceiveValue(null);
                    return false;
                }
            }
        });

        webView.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            openExternal(Uri.parse(url));
        });
    }

    /** true si la URL ya fue manejada (deep link propio o enlace externo). */
    private boolean handleUrl(Uri uri) {
        if (uri == null) return false;
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase();
        if ("donexto".equals(scheme)) {
            handleDeepLink(new Intent(Intent.ACTION_VIEW, uri));
            return true;
        }
        if ("https".equals(scheme) || "http".equals(scheme)) {
            String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase();
            if (isInternalHost(host)) return false;
            openExternal(uri);
            return true;
        }
        if ("about".equals(scheme) || "data".equals(scheme) || "blob".equals(scheme) || "javascript".equals(scheme)) {
            return false;
        }
        // mailto:, tel:, intent:, etc.
        openExternal(uri);
        return true;
    }

    private boolean isInternalHost(String host) {
        if (host.equals(APP_HOST) || host.endsWith(".donexto.com") || host.equals("donexto.com")) return true;
        if (host.endsWith(".supabase.co") || host.endsWith(".supabase.com")) return true;
        // Accesos de proveedores dentro de la misma vista para conservar la sesión.
        return host.equals("accounts.google.com") || host.equals("accounts.youtube.com")
                || host.endsWith(".google.com") && host.startsWith("accounts")
                || host.equals("login.microsoftonline.com") || host.equals("login.live.com")
                || host.equals("login.yahoo.com") || host.equals("api.login.yahoo.com")
                || host.equals("appleid.apple.com")
                || host.equals("challenges.cloudflare.com");
    }

    private void openExternal(Uri uri) {
        try {
            Intent i = new Intent(Intent.ACTION_VIEW, uri);
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
        } catch (Exception ignored) {
            // Sin navegador disponible: no se hace nada, la app sigue abierta.
        }
    }

    private void handleDeepLink(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction())) return;
        Uri uri = intent.getData();
        if (uri == null || !"donexto".equalsIgnoreCase(uri.getScheme())) return;
        if (!"notificaciones".equalsIgnoreCase(uri.getHost())) return;
        String path = uri.getPath() == null ? "" : uri.getPath().toLowerCase();
        if (path.startsWith("/permiso")) {
            requestNotificationPermissionInternal(true);
        } else {
            openNotificationSettingsInternal();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleDeepLink(intent);
    }

    // ---------- Sonido de avisos ----------

    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm == null) return;
        AudioAttributes attrs = new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_NOTIFICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build();
        NotificationChannel channel = new NotificationChannel(
                NOTIFICATION_CHANNEL_ID,
                getString(R.string.notification_channel_name),
                NotificationManager.IMPORTANCE_DEFAULT);
        channel.setDescription(getString(R.string.notification_channel_description));
        channel.setSound(notificationSoundUri(), attrs);
        // No activa vibración adicional: la vibración sigue controlada por Donexto.
        channel.enableVibration(false);

        int previousImportance = -1;
        for (NotificationChannel existing : nm.getNotificationChannels()) {
            String id = existing.getId();
            if (id.startsWith(NOTIFICATION_CHANNEL_PREFIX) && !id.equals(NOTIFICATION_CHANNEL_ID)) {
                // Conserva el bloqueo o silencio que el usuario haya elegido.
                if (existing.getImportance() == NotificationManager.IMPORTANCE_NONE
                        || existing.getImportance() < NotificationManager.IMPORTANCE_DEFAULT) {
                    previousImportance = existing.getImportance();
                }
                nm.deleteNotificationChannel(id);
            }
        }
        if (previousImportance >= 0 && nm.getNotificationChannel(NOTIFICATION_CHANNEL_ID) == null) {
            channel.setImportance(previousImportance);
        }
        nm.createNotificationChannel(channel);
    }

    private Uri notificationSoundUri() {
        // Usa el nombre del recurso, estable aunque cambie el ID numérico entre compilaciones.
        return Uri.parse(ContentResolver.SCHEME_ANDROID_RESOURCE + "://" + getPackageName()
                + "/raw/" + getResources().getResourceEntryName(R.raw.donexto_notify));
    }

    private void releaseAlertPlayer() {
        if (alertPlayer != null) {
            try {
                alertPlayer.release();
            } catch (RuntimeException ignored) {
            }
            alertPlayer = null;
        }
    }

    private boolean playBundledAlert(double volume) {
        if (destroyed || Double.isNaN(volume) || Double.isInfinite(volume)) return false;
        final float level = (float) Math.max(0.0, Math.min(1.0, volume));
        if (level == 0f) return true;
        final CountDownLatch done = new CountDownLatch(1);
        final AtomicBoolean played = new AtomicBoolean(false);
        final AtomicBoolean cancelled = new AtomicBoolean(false);
        final Object lock = new Object();
        runOnUiThread(() -> {
          synchronized (lock) {
            try {
                if (destroyed || cancelled.get() || !isTrustedPage()) return;
                releaseAlertPlayer();
                // Mismo flujo multimedia que usa el audio de la versión web.
                AudioAttributes attrs = new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build();
                MediaPlayer player = MediaPlayer.create(MainActivity.this, R.raw.donexto_notify, attrs, 0);
                if (player == null) return;
                alertPlayer = player;
                player.setVolume(level, level);
                player.setOnCompletionListener(mp -> {
                    if (alertPlayer == mp) releaseAlertPlayer();
                });
                player.setOnErrorListener((mp, what, extra) -> {
                    if (alertPlayer == mp) releaseAlertPlayer();
                    return true;
                });
                player.start();
                played.set(true);
            } catch (RuntimeException e) {
                releaseAlertPlayer();
            } finally {
                done.countDown();
            }
          }
        });
        try {
            if (!done.await(1500, TimeUnit.MILLISECONDS)) {
                // Evita que el sonido nativo empiece tarde y se duplique con el respaldo web.
                synchronized (lock) {
                    cancelled.set(true);
                    return played.get();
                }
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            synchronized (lock) {
                cancelled.set(true);
                return played.get();
            }
        }
        return played.get();
    }

    // ---------- Notificaciones ----------

    private boolean notificationsEnabled() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            return false;
        }
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        return nm == null || nm.areNotificationsEnabled();
    }

    private String permissionState() {
        if (notificationsEnabled()) return "granted";
        SharedPreferences p = getSharedPreferences(PREFS, MODE_PRIVATE);
        if (Build.VERSION.SDK_INT >= 33
                && p.getBoolean(KEY_ASKED, false)
                && !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)) {
            return "blocked";
        }
        return "denied";
    }

    private void askNotificationPermissionOnce() {
        if (Build.VERSION.SDK_INT < 33) return;
        SharedPreferences p = getSharedPreferences(PREFS, MODE_PRIVATE);
        if (p.getBoolean(KEY_ASKED, false)) return;
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) return;
        p.edit().putBoolean(KEY_ASKED, true).apply();
        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIFICATIONS);
    }

    /** Pide el permiso; si ya no se puede mostrar el diálogo, abre los ajustes de notificaciones. */
    private void requestNotificationPermissionInternal(boolean openSettingsIfBlocked) {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            SharedPreferences p = getSharedPreferences(PREFS, MODE_PRIVATE);
            boolean asked = p.getBoolean(KEY_ASKED, false);
            if (asked && !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)
                    && openSettingsIfBlocked) {
                openNotificationSettingsInternal();
                return;
            }
            p.edit().putBoolean(KEY_ASKED, true).apply();
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIFICATIONS);
            return;
        }
        if (!notificationsEnabled() && openSettingsIfBlocked) {
            openNotificationSettingsInternal();
        } else {
            notifyWeb();
        }
    }

    private void openNotificationSettingsInternal() {
        Intent intent;
        if (Build.VERSION.SDK_INT >= 26) {
            intent = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
            intent.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
        } else {
            intent = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.fromParts("package", getPackageName(), null));
        }
        try {
            startActivity(intent);
        } catch (ActivityNotFoundException e) {
            try {
                startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        Uri.fromParts("package", getPackageName(), null)));
            } catch (ActivityNotFoundException ignored) {
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_NOTIFICATIONS) {
            notifyWeb();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        notifyWeb();
    }

    private void notifyWeb() {
        if (webView == null) return;
        final String state = permissionState();
        webView.post(() -> webView.evaluateJavascript(
                "(function(){try{window.dispatchEvent(new CustomEvent('donexto:notificaciones',{detail:{estado:'"
                        + state + "'}}));}catch(e){}})();", null));
    }

    private boolean isTrustedPage() {
        String url = currentUrl;
        if (url == null) return false;
        Uri u = Uri.parse(url);
        return "https".equalsIgnoreCase(u.getScheme()) && APP_HOST.equalsIgnoreCase(u.getHost());
    }

    /** Puente JS: window.DonextoAndroid.* (solo responde si la página es https://app.donexto.com). */
    private class DonextoBridge {
        @JavascriptInterface
        public boolean isNativeApp() {
            return true;
        }

        @JavascriptInterface
        public String getPlatform() {
            return "android";
        }

        @JavascriptInterface
        public String getVersion() {
            return versionName();
        }

        @JavascriptInterface
        public String getNotificationPermission() {
            return permissionState();
        }

        @JavascriptInterface
        public boolean areNotificationsEnabled() {
            return notificationsEnabled();
        }

        @JavascriptInterface
        public void requestNotificationPermission() {
            if (!isTrustedPage()) return;
            runOnUiThread(() -> requestNotificationPermissionInternal(true));
        }

        @JavascriptInterface
        public boolean playNotificationSound(double volume) {
            if (!isTrustedPage()) return false;
            return playBundledAlert(volume);
        }

        @JavascriptInterface
        public void openNotificationSettings() {
            if (!isTrustedPage()) return;
            runOnUiThread(() -> openNotificationSettingsInternal());
        }
    }

    private String versionName() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "1.0";
        }
    }

    // ---------- Sin conexión ----------

    private View buildOfflineView() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(android.view.Gravity.CENTER);
        box.setBackgroundColor(getColor(R.color.donexto_background));
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText(R.string.offline_title);
        title.setTextColor(Color.WHITE);
        title.setTextSize(22);
        title.setGravity(android.view.Gravity.CENTER);
        box.addView(title);

        TextView body = new TextView(this);
        body.setText(R.string.offline_body);
        body.setTextColor(Color.LTGRAY);
        body.setTextSize(16);
        body.setGravity(android.view.Gravity.CENTER);
        body.setPadding(0, pad / 2, 0, pad);
        box.addView(body);

        Button retry = new Button(this);
        retry.setText(R.string.offline_retry);
        retry.setOnClickListener(v -> {
            offlineView.setVisibility(View.GONE);
            webView.setVisibility(View.VISIBLE);
            webView.loadUrl(APP_URL);
        });
        box.addView(retry);
        return box;
    }

    // ---------- Ciclo de vida ----------

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_FILE && fileCallback != null) {
            fileCallback.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data));
            fileCallback = null;
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (webView != null) webView.saveState(outState);
    }

    @Override
    protected void onPause() {
        CookieManager.getInstance().flush();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        destroyed = true;
        releaseAlertPlayer();
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
