package org.loci.app;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.view.Gravity;
import android.view.PixelCopy;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.SslErrorHandler;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

/**
 * One Loci as an app: the pages of your own server, in the app menu, with a login that stays. It asks once where that server is;
 * an app built with several places (-Pplaces) asks instead which one to open, each with its own login.
 * Nothing in here knows a password, and no other address opens inside it.
 */
public class LociActivity extends Activity {
    private static final int PICK = 1, EDGE = 64;   // EDGE: pixels read along one edge
    private static final long AGAIN_MS = 10000, SLOW_MS = 8000;       // an address behind a VPN that is off gives no answer at all, for minutes
    private static final long LOOK_MS = 700;        // the page can change its colours without loading again
    private SharedPreferences kept;
    private String home;
    private FrameLayout root;
    private WebView web;
    private Bars bars;
    private final Runnable look = this::lookAtColours;
    private final Runnable slow = () -> away(R.string.away, R.string.away_more);
    private boolean gone;                           // there is no Loci on the screen, and it said so
    private final Runnable again = () -> web.loadUrl(home + "/");
    private LinearLayout card;
    private TextView line, more, problem;
    private EditText entry;
    private Button go, other;
    private View full;
    private WebChromeClient.CustomViewCallback fullDone;
    private ValueCallback<Uri[]> picking;
    private java.util.List<Places.Place> places;
    private LinearLayout chooser;
    private boolean fresh;                          // a place was just chosen: what came before is no way back
    private TextView chooseTitle, chooseUnder;
    private final java.util.List<TextView[]> tileWords = new java.util.ArrayList<>();
    private final java.util.List<GradientDrawable> tileEdges = new java.util.ArrayList<>();
    private final java.util.List<FrameLayout> marks = new java.util.ArrayList<>();
    // The theme chosen in Loci, as last seen (its name and seven colours, see Look): the choice and its marks wear it too.
    private static final String LOOK = "(() => { const s = getComputedStyle(document.documentElement); return (document.documentElement.dataset.accent || '') + '|' + ['--canvas', '--ink', '--muted', '--accent', '--sidebar', '--folder', '--surface'].map(n => s.getPropertyValue(n).trim()).join(','); })()";

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        kept = getSharedPreferences("loci", MODE_PRIVATE);
        places = Places.parse(getString(R.string.places));
        home = Address.origin(kept.getString("address", getString(R.string.preset)));
        root = new FrameLayout(this);
        bars = new Bars(getColor(R.color.background));
        root.setBackground(bars);
        web = new WebView(this);
        web.setBackgroundColor(Color.TRANSPARENT);
        root.addView(web);
        card = card();
        root.addView(card);
        chooser = chooser();
        root.addView(chooser);
        setContentView(root);
        // Edge to edge is the rule since Android 15: keep the page clear of the bars, the camera hole and the keyboard.
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            android.graphics.Insets room = full != null ? android.graphics.Insets.NONE
                    : insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(room.left, room.top, room.right, room.bottom);
            return WindowInsets.CONSUMED;
        });
        barLetters();

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setGeolocationEnabled(false);
        settings.setSupportMultipleWindows(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebViewClient(new Pages());
        web.setWebChromeClient(new Chrome());
        web.setDownloadListener((url, agent, disposition, mime, length) -> download(url, agent, disposition, mime));
        getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::back);
        if (several() && (state == null || home.isEmpty() || web.restoreState(state) == null)) choose();
        else if (home.isEmpty()) ask();
        else { opening(); if (state == null || web.restoreState(state) == null) start(); }
    }

    // ---- when there is no Loci on the screen -----------------------------------------------------------------------

    private int dp(float size) { return Math.round(size * getResources().getDisplayMetrics().density); }

    private LinearLayout card() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(dp(28), dp(24), dp(28), dp(24));
        box.setBackgroundColor(getColor(R.color.background));
        box.setClickable(true);  // what lies under it gets no taps
        ImageView icon = new ImageView(this);
        icon.setImageResource(R.drawable.ic_launcher);
        line = words(24, R.color.words);
        line.setTypeface(Typeface.create(Typeface.SERIF, Typeface.BOLD));
        more = words(16, R.color.quiet);
        problem = words(14, R.color.words);
        entry = new EditText(this);
        entry.setSingleLine();
        entry.setHint("https://loci.example");
        entry.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        entry.setImeOptions(EditorInfo.IME_ACTION_GO);
        entry.setOnEditorActionListener((view, action, event) -> { chosen(); return true; });
        go = button(true);
        other = button(false);
        other.setText(places.size() > 1 ? R.string.elsewhere : R.string.other);
        other.setOnClickListener(view -> { if (several()) choose(); else ask(); });
        place(box, icon, dp(96), dp(96), 0);
        place(box, line, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 20);
        place(box, more, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 8);
        place(box, entry, dp(320), LinearLayout.LayoutParams.WRAP_CONTENT, 20);
        place(box, problem, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 4);
        place(box, go, LinearLayout.LayoutParams.WRAP_CONTENT, dp(52), 20);
        place(box, other, LinearLayout.LayoutParams.WRAP_CONTENT, dp(48), 8);
        box.setVisibility(View.GONE);
        return box;
    }

    private boolean several() { return places.size() > 1; }

    /** One tile per place, above each other: the icon, the name and its line. */
    private LinearLayout chooser() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(dp(28), dp(24), dp(28), dp(24));
        box.setBackgroundColor(getColor(R.color.background));
        box.setClickable(true);
        TextView title = words(24, R.color.words);
        title.setTypeface(Typeface.create(Typeface.SERIF, Typeface.BOLD));
        title.setText(R.string.choose);
        TextView under = words(16, R.color.quiet);
        under.setText(R.string.choose_more);
        chooseTitle = title;
        chooseUnder = under;
        place(box, title, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 0);
        place(box, under, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 8);
        for (Places.Place one : places) place(box, tile(one), dp(300), LinearLayout.LayoutParams.WRAP_CONTENT, 20);
        box.setVisibility(View.GONE);
        return box;
    }

    private LinearLayout tile(Places.Place one) {
        LinearLayout tile = new LinearLayout(this);
        tile.setOrientation(LinearLayout.VERTICAL);
        tile.setGravity(Gravity.CENTER);
        tile.setPadding(dp(20), dp(20), dp(20), dp(18));
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(24));
        shape.setStroke(dp(2), getColor(R.color.gold));
        shape.setColor(Color.TRANSPARENT);
        tile.setBackground(shape);
        tileEdges.add(shape);
        tile.setClickable(true);
        tile.setFocusable(true);
        tile.setContentDescription(one.name());
        FrameLayout icon = mark();
        TextView name = words(22, R.color.words);
        name.setTypeface(Typeface.create(Typeface.SERIF, Typeface.BOLD));
        name.setText(one.name());
        place(tile, icon, dp(72), dp(72), 0);
        place(tile, name, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 10);
        if (!one.line().isEmpty()) {
            TextView line = words(14, R.color.quiet);
            line.setText(one.line());
            place(tile, line, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 2);
        }
        tileWords.add(new TextView[] {name, tile.getChildCount() > 2 ? (TextView) tile.getChildAt(2) : null});
        tile.setOnClickListener(view -> pick(one));
        return tile;
    }

    /** The mark in layers that take the colours of a theme: a circle, the folder (back, paper, front) and its pin, or for Signature the heel. */
    private FrameLayout mark() {
        FrameLayout mark = new FrameLayout(this);
        GradientDrawable circle = new GradientDrawable();
        circle.setShape(GradientDrawable.OVAL);
        mark.setBackground(circle);
        for (int layer : new int[] {R.drawable.mark_back, R.drawable.mark_paper, R.drawable.mark_front, R.drawable.mark_pin, R.drawable.mark_heel}) {
            ImageView view = new ImageView(this);
            view.setImageResource(layer);
            view.setScaleType(ImageView.ScaleType.FIT_CENTER);
            mark.addView(view, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        }
        marks.add(mark);
        return mark;
    }

    private void paint(FrameLayout mark, int[] look, boolean heel) {
        int sidebar = look != null ? look[4] : 0xFF173B33, folder = look != null ? look[5] : 0xFFEEBB62;
        int paper = look != null ? look[6] : 0xFFFBF5E6, back = look != null ? Look.darker(folder) : 0xFFB97F2B;
        ((GradientDrawable) mark.getBackground()).setColor(look != null ? sidebar : 0xFF1A463E);
        int[] tints = {back, paper, folder, sidebar, 0xFFF2A93B};
        for (int i = 0; i < 5; i++) {
            ImageView layer = (ImageView) mark.getChildAt(i);
            layer.setColorFilter(tints[i]);
            layer.setVisibility(i == 3 && heel || i == 4 && !heel ? View.GONE : View.VISIBLE);
        }
    }

    private void choose() {
        quiet();
        web.stopLoading();
        gone = false;
        card.setVisibility(View.GONE);
        dress();
        chooser.setVisibility(View.VISIBLE);
    }

    /** The choice in the colours of the theme last seen in Loci; before any was seen, the app's own. */
    private void dress() {
        String seen = kept.getString("look", "");
        int[] look = Look.parse(seen);
        for (FrameLayout mark : marks) paint(mark, look, "signature".equals(Look.name(seen)));
        int canvas = look != null ? look[0] : getColor(R.color.background), ink = look != null ? look[1] : getColor(R.color.words);
        int muted = look != null ? look[2] : getColor(R.color.quiet), accent = look != null ? look[3] : getColor(R.color.gold);
        chooser.setBackgroundColor(canvas);
        chooseTitle.setTextColor(ink);
        chooseUnder.setTextColor(muted);
        for (TextView[] pair : tileWords) { pair[0].setTextColor(ink); if (pair[1] != null) pair[1].setTextColor(muted); }
        for (GradientDrawable edge : tileEdges) edge.setStroke(dp(2), accent);
        bars.set(canvas, canvas);
        barLetters();
    }

    /** Remembers the colours of the theme on the page now; the next choice wears them. */
    private void notice() {
        if (!several()) return;
        web.evaluateJavascript(LOOK, value -> {
            String text = value == null ? "" : value.replace("\"", "");
            if (Look.parse(text) != null) kept.edit().putString("look", text).apply();
        });
    }

    private void pick(Places.Place one) {
        home = one.address();
        kept.edit().putString("address", home).apply();
        chooser.setVisibility(View.GONE);
        fresh = true;
        opening();
        web.loadUrl(home + "/");
    }

    private TextView words(float size, int colour) {
        TextView text = new TextView(this);
        text.setTextSize(size);
        text.setTextColor(getColor(colour));
        text.setGravity(Gravity.CENTER);
        return text;
    }

    private Button button(boolean first) {
        Button button = new Button(this);
        button.setAllCaps(false);
        button.setTextSize(16);
        button.setPadding(dp(28), 0, dp(28), 0);
        button.setStateListAnimator(null);
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(16));
        shape.setColor(first ? getColor(R.color.gold) : Color.TRANSPARENT);
        button.setBackground(shape);
        button.setTextColor(first ? 0xFF1D2B22 : getColor(R.color.quiet));
        return button;
    }

    private void place(LinearLayout box, View view, int width, int height, int above) {
        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(width, height);
        at.topMargin = dp(above);
        box.addView(view, at);
    }

    private void say(int title, int text, boolean asking) {
        line.setText(title);
        more.setText(text);
        more.setVisibility(View.VISIBLE);
        go.setVisibility(View.VISIBLE);
        problem.setText("");
        entry.setVisibility(asking ? View.VISIBLE : View.GONE);
        problem.setVisibility(asking ? View.VISIBLE : View.GONE);
        other.setVisibility(asking ? View.GONE : View.VISIBLE);
        go.setText(asking ? R.string.open : R.string.again);
        go.setOnClickListener(view -> { if (asking) chosen(); else start(); });
        card.setVisibility(View.VISIBLE);
        bars.set(getColor(R.color.background), getColor(R.color.background));
        barLetters();
    }

    /** While nothing has come yet: the icon and one line, and after a while the reason it may take so long. */
    private void opening() {
        say(R.string.opening, R.string.away_more, false);
        more.setVisibility(View.GONE);
        go.setVisibility(View.GONE);
        other.setVisibility(View.GONE);
        gone = false;
        quiet();
        root.postDelayed(slow, SLOW_MS);
    }

    /** Says what is wrong, and goes on trying behind it: a VPN that comes on, or a server that starts, needs no tap. */
    private void away(int title, int text) {
        quiet();
        if (!gone) say(title, text, false);
        gone = true;
        if (title != R.string.unsafe) root.postDelayed(again, AGAIN_MS);
    }

    private void quiet() {
        root.removeCallbacks(slow);
        root.removeCallbacks(again);
    }

    private void ask() {
        quiet();
        web.stopLoading();
        gone = false;
        say(R.string.where, R.string.where_more, true);
        entry.setText(home);
        entry.requestFocus();
    }

    private void chosen() {
        String address = Address.origin(entry.getText().toString());
        if (address.isEmpty()) { problem.setText(R.string.no_address); return; }
        home = address;
        kept.edit().putString("address", address).apply();
        getWindow().getInsetsController().hide(WindowInsets.Type.ime());
        start();
    }

    private void start() {
        opening();
        String at = web.getUrl();
        web.loadUrl(at != null && Address.inside(home, at) ? at : home + "/");
    }

    // ---- the strips behind the clock and the gesture bar -----------------------------------------------------------

    /** Reads the pixels along both edges of the page as they are on the screen: right for a colour, a gradient or a picture. */
    private void lookAtColours() {
        web.removeCallbacks(look);
        web.postDelayed(look, LOOK_MS);
        if (card.getVisibility() == View.VISIBLE || chooser.getVisibility() == View.VISIBLE || full != null || web.getWidth() < EDGE || web.getHeight() < EDGE) return;
        int[] at = new int[2];
        web.getLocationInWindow(at);
        int right = at[0] + web.getWidth(), bottom = at[1] + web.getHeight();
        edge(new Rect(at[0], at[1] + 1, right, at[1] + 2), true);
        edge(new Rect(at[0], bottom - 2, right, bottom - 1), false);
    }

    private void edge(Rect row, boolean top) {
        Bitmap pixels = Bitmap.createBitmap(EDGE, 1, Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(getWindow(), row, pixels, result -> {
                if (result != PixelCopy.SUCCESS || card.getVisibility() == View.VISIBLE) return;
                int[] colours = new int[EDGE];
                pixels.getPixels(colours, 0, EDGE, 0, 0, EDGE, 1);
                int colour = Bars.background(colours);
                bars.set(top ? colour : bars.top(), top ? bars.bottom() : colour);
                barLetters();
            }, root.getHandler());
        } catch (IllegalArgumentException notDrawnYet) { /* the next look comes in a moment */ }
    }

    private void barLetters() {
        int status = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS, navigation = WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
        getWindow().getInsetsController().setSystemBarsAppearance((Bars.light(bars.top()) ? status : 0) | (Bars.light(bars.bottom()) ? navigation : 0), status | navigation);
    }

    // ---- what the page asks of the phone ---------------------------------------------------------------------------

    /** First what lies on top in Loci itself (a menu, a window, what was chosen), then one folder back, then out. */
    private void back() {
        if (full != null) { leaveFull(); return; }
        if (chooser.getVisibility() == View.VISIBLE) { moveTaskToBack(true); return; }
        if (card.getVisibility() == View.VISIBLE) { if (several()) choose(); else moveTaskToBack(true); return; }
        web.evaluateJavascript("window.lociBack ? window.lociBack() : false", closed -> {
            if ("true".equals(closed)) return;
            if (web.canGoBack()) web.goBack(); else if (several()) { notice(); root.postDelayed(this::choose, 120); } else moveTaskToBack(true);
        });
    }

    private void outside(Uri uri) {
        String scheme = uri.getScheme();
        if (!"https".equals(scheme) && !"http".equals(scheme) && !"mailto".equals(scheme)) return;
        try { startActivity(new Intent(Intent.ACTION_VIEW, uri)); } catch (ActivityNotFoundException ignored) { }
    }

    private void download(String url, String agent, String disposition, String mime) {
        if (!Address.inside(home, url)) return;
        String name = Address.fileName(disposition, URLUtil.guessFileName(url, disposition, mime));
        DownloadManager.Request request = new DownloadManager.Request(Uri.parse(url));
        String cookie = CookieManager.getInstance().getCookie(url);
        if (cookie != null) request.addRequestHeader("Cookie", cookie);
        request.addRequestHeader("User-Agent", agent);
        request.setMimeType(mime);
        request.setTitle(name);
        request.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
        request.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
        getSystemService(DownloadManager.class).enqueue(request);
        Toast.makeText(this, getString(R.string.saving, name), Toast.LENGTH_SHORT).show();
    }

    private void leaveFull() {
        if (full == null) return;
        root.removeView(full);
        full = null;
        web.setVisibility(View.VISIBLE);
        getWindow().getInsetsController().show(WindowInsets.Type.systemBars());
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        root.requestApplyInsets();
        if (fullDone != null) fullDone.onCustomViewHidden();
        fullDone = null;
    }

    private final class Pages extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            if (!request.isForMainFrame() || Address.inside(home, request.getUrl().toString())) return false;
            if (request.hasGesture()) outside(request.getUrl());  // a page cannot open the browser by itself
            return true;
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (request.isForMainFrame() && entry.getVisibility() != View.VISIBLE) away(R.string.away, R.string.away_more);
        }

        @Override
        public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
            handler.cancel();
            gone = false;
            away(R.string.unsafe, R.string.unsafe_more);
        }

        /** The first picture of a page is there: of Loci, or the error page of the web view itself, which nobody has to see. */
        @Override
        public void onPageCommitVisible(WebView view, String url) {
            if (!Address.inside(home, url)) return;
            view.evaluateJavascript("location.protocol", protocol -> {
                if (!"\"https:\"".equals(protocol) || entry.getVisibility() == View.VISIBLE) return;
                quiet();
                gone = false;
                card.setVisibility(View.GONE);
            });
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            if (fresh && Address.inside(home, url)) { view.clearHistory(); fresh = false; }
            if (Address.inside(home, url)) notice();
            lookAtColours();
        }
    }

    private final class Chrome extends WebChromeClient {
        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> done, FileChooserParams wanted) {
            if (picking != null) picking.onReceiveValue(null);
            picking = done;
            Intent intent = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
            intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, wanted.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
            try { startActivityForResult(intent, PICK); return true; }
            catch (ActivityNotFoundException e) { picking = null; return false; }
        }

        @Override
        public void onShowCustomView(View view, CustomViewCallback done) {
            if (full != null) { done.onCustomViewHidden(); return; }
            full = view;
            fullDone = done;
            web.setVisibility(View.GONE);
            root.addView(view);
            getWindow().getInsetsController().hide(WindowInsets.Type.systemBars());
            getWindow().getInsetsController().setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            root.requestApplyInsets();
        }

        @Override
        public void onHideCustomView() { leaveFull(); }
        // The camera, the microphone and the place of this phone stay refused: WebChromeClient's own answer.
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        if (code != PICK || picking == null) return;
        Uri[] files = null;
        if (result == RESULT_OK && data != null) {
            ClipData several = data.getClipData();
            if (several != null) {
                files = new Uri[several.getItemCount()];
                for (int i = 0; i < files.length; i++) files[i] = several.getItemAt(i).getUri();
            } else if (data.getData() != null) files = new Uri[] {data.getData()};
        }
        picking.onReceiveValue(files);
        picking = null;
    }

    @Override
    protected void onSaveInstanceState(Bundle out) { super.onSaveInstanceState(out); web.saveState(out); }

    @Override
    protected void onPause() { if (chooser.getVisibility() != View.VISIBLE && card.getVisibility() != View.VISIBLE) notice(); CookieManager.getInstance().flush(); web.removeCallbacks(look); root.removeCallbacks(again); web.onPause(); super.onPause(); }

    @Override
    protected void onResume() { super.onResume(); web.onResume(); lookAtColours(); if (gone) start(); }

    @Override
    protected void onDestroy() { root.removeView(web); web.destroy(); super.onDestroy(); }
}
