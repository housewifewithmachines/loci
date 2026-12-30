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
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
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
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;
import java.util.function.ToIntFunction;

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
    private final Handler later = new Handler(Looper.getMainLooper());   // everything that waits, so that it can stop at once
    private int turn;                               // which screen this is: an answer that belongs to an earlier one comes too late
    private boolean paused, unsafe;
    private final Runnable look = this::lookAtColours;
    private final Runnable slow = () -> away(R.string.away, R.string.away_more);
    private boolean gone;                           // there is no Loci on the screen, and it said so
    private final Runnable again = this::load;
    private ScrollView card, chooser;
    private TextView line, more, problem;
    private EditText entry;
    private Button go, other;
    private View full;
    private WebChromeClient.CustomViewCallback fullDone;
    private ValueCallback<Uri[]> picking;
    private List<Places.Place> places;
    private boolean fresh;                          // a place was just chosen: what came before is no way back
    private Looks looks;
    // What each of the two screens of the app itself does to wear a look. Every view that has a colour adds its own line.
    private final List<Consumer<Look>> choice = new ArrayList<>(), between = new ArrayList<>();
    // The theme of the page (its name and seven colours, see Look), and whether there is something to see on it yet.
    private static final String LOOK = "(() => { const s = getComputedStyle(document.documentElement); return (document.documentElement.dataset.accent || '') + '|' + ['--canvas', '--ink', '--muted', '--accent', '--sidebar', '--folder', '--surface'].map(n => s.getPropertyValue(n).trim()).join(','); })()";
    private static final String ARRIVED = "document.documentElement.dataset.arrived !== undefined";
    private static final long PEEK_MS = 40, PATIENCE_MS = 1500, FADE_MS = 160;   // PATIENCE: an older Loci never says that it arrived, and a page can hang
    private static final int HEEL = 0xFFF2A93B;     // the heel in the mark of Signature is amber, whatever the colours around it
    // The first thing Android draws, before any of this runs, in the look of the last time (values/splash.xml).
    private static final Map<String, Integer> SPLASH = Map.ofEntries(
            Map.entry("saffron_light", R.style.Splash_saffron_light),
            Map.entry("saffron_dark", R.style.Splash_saffron_dark),
            Map.entry("coral_light", R.style.Splash_coral_light),
            Map.entry("coral_dark", R.style.Splash_coral_dark),
            Map.entry("sage_light", R.style.Splash_sage_light),
            Map.entry("sage_dark", R.style.Splash_sage_dark),
            Map.entry("blue_light", R.style.Splash_blue_light),
            Map.entry("blue_dark", R.style.Splash_blue_dark),
            Map.entry("lavender_light", R.style.Splash_lavender_light),
            Map.entry("lavender_dark", R.style.Splash_lavender_dark),
            Map.entry("graphite_light", R.style.Splash_graphite_light),
            Map.entry("graphite_dark", R.style.Splash_graphite_dark),
            Map.entry("signature_light", R.style.Splash_signature_light),
            Map.entry("signature_dark", R.style.Splash_signature_dark));

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        kept = getSharedPreferences("loci", MODE_PRIVATE);
        places = Places.parse(getString(R.string.places));
        home = Address.origin(kept.getString("address", getString(R.string.preset)));
        looks = new Looks(key -> kept.getString(key, ""), (key, text) -> kept.edit().putString(key, text).apply(),
                new Look("house", getColor(R.color.background), getColor(R.color.words), getColor(R.color.quiet), getColor(R.color.gold), getColor(R.color.room), getColor(R.color.gold), 0xFFFBF5E6));
        root = new FrameLayout(this);
        int canvas = looks.of(home, night()).canvas();
        bars = new Bars(canvas);
        getWindow().setBackgroundDrawable(new ColorDrawable(canvas));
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
        boolean back = state != null && !home.isEmpty() && web.restoreState(state) != null;
        if (back) opening(); else if (several()) choose(); else if (home.isEmpty()) ask(); else start();
    }

    // ---- when there is no Loci on the screen -----------------------------------------------------------------------

    private int dp(float size) { return Math.round(size * getResources().getDisplayMetrics().density); }

    private ScrollView card() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(dp(28), dp(24), dp(28), dp(24));
        FrameLayout icon = mark();
        between.add(look -> paint(icon, look));
        line = words(24, Look::ink, between);
        line.setTypeface(Typeface.create(Typeface.SERIF, Typeface.BOLD));
        more = words(16, Look::muted, between);
        problem = words(14, Look::ink, between);
        entry = new EditText(this);
        between.add(look -> {
            entry.setTextColor(look.ink());
            entry.setHintTextColor(look.muted());
            entry.setBackgroundTintList(ColorStateList.valueOf(look.accent()));
            entry.setHighlightColor(look.accent() & 0x00FFFFFF | 0x55000000);
            for (Drawable part : new Drawable[] {entry.getTextCursorDrawable(), entry.getTextSelectHandle(), entry.getTextSelectHandleLeft(), entry.getTextSelectHandleRight()}) if (part != null) part.setTint(look.accent());
        });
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
        place(box, entry, width(), LinearLayout.LayoutParams.WRAP_CONTENT, 20);
        place(box, problem, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 4);
        place(box, go, LinearLayout.LayoutParams.WRAP_CONTENT, dp(52), 20);
        place(box, other, LinearLayout.LayoutParams.WRAP_CONTENT, dp(48), 8);
        return tall(box, between);
    }

    private boolean several() { return places.size() > 1; }

    /** One tile per place, above each other: the icon, the name and its line. */
    private ScrollView chooser() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(dp(28), dp(24), dp(28), dp(24));
        TextView title = words(24, Look::ink, choice);
        title.setTypeface(Typeface.create(Typeface.SERIF, Typeface.BOLD));
        title.setText(R.string.choose);
        TextView under = words(16, Look::muted, choice);
        under.setText(R.string.choose_more);
        place(box, title, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 0);
        place(box, under, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 8);
        for (Places.Place one : places) place(box, tile(one), width(), LinearLayout.LayoutParams.WRAP_CONTENT, 20);
        return tall(box, choice);
    }

    private LinearLayout tile(Places.Place one) {
        LinearLayout tile = new LinearLayout(this);
        tile.setOrientation(LinearLayout.VERTICAL);
        tile.setGravity(Gravity.CENTER);
        tile.setPadding(dp(20), dp(20), dp(20), dp(18));
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(24));
        shape.setColor(Color.TRANSPARENT);
        RippleDrawable pressed = pressable(shape, 24);
        tile.setBackground(pressed);
        choice.add(look -> { shape.setStroke(dp(2), looks.of(one.address(), night()).accent()); pressed.setColor(glow(look)); });
        tile.setClickable(true);
        tile.setFocusable(true);
        tile.setContentDescription(one.name());
        FrameLayout icon = mark();
        choice.add(look -> paint(icon, looks.of(one.address(), night())));  // the mark and the edge in its own colours: that is where it goes
        TextView name = words(22, Look::ink, choice);
        name.setTypeface(Typeface.create(Typeface.SERIF, Typeface.BOLD));
        name.setText(one.name());
        place(tile, icon, dp(72), dp(72), 0);
        place(tile, name, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 10);
        if (!one.line().isEmpty()) {
            TextView line = words(14, Look::muted, choice);
            line.setText(one.line());
            place(tile, line, LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT, 2);
        }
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
        return mark;
    }

    private void paint(FrameLayout mark, Look look) {
        ((GradientDrawable) mark.getBackground()).setColor(look.sidebar());
        int[] tints = {look.back(), look.surface(), look.folder(), look.sidebar(), HEEL};
        for (int i = 0; i < tints.length; i++) {
            ImageView layer = (ImageView) mark.getChildAt(i);
            layer.setColorFilter(tints[i]);
            layer.setVisibility(i == 3 && look.heel() || i == 4 && !look.heel() ? View.GONE : View.VISIBLE);
        }
    }

    // ---- what the app itself wears ---------------------------------------------------------------------------------

    private boolean night() { return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES; }

    /** One of the two screens in this look, with the strips above and below it. */
    private void wear(List<Consumer<Look>> screen, Look look) {
        screen.forEach(part -> part.accept(look));
        splash(look);
        bars.set(look.canvas(), look.canvas());
        barLetters();
    }

    /** Asks the page how it looks and remembers that, for this place and for the first picture of the next start. Null: it did not say. */
    private void learn(Consumer<Look> then) {
        String at = home, page = web.getUrl();
        boolean night = night();
        if (page == null || !Address.inside(at, page)) { then.accept(null); return; }   // what is there belongs to another place
        web.evaluateJavascript(LOOK, text -> {
            Look look = looks.keep(at, night, text == null ? "" : text.replace("\"", ""));
            if (look != null) splash(look);
            then.accept(look);
        });
    }

    /** Android keeps this between two starts. */
    private void splash(Look look) { getSplashScreen().setSplashScreenTheme(SPLASH.getOrDefault(look.splash(), Bars.light(look.canvas()) ? R.style.Splash_saffron_light : R.style.Splash_saffron_dark)); }

    private void choose() {
        quiet();
        turn++;
        web.stopLoading();
        gone = false;
        card.setVisibility(View.GONE);
        wear(choice, looks.of(home, night()));  // of the place that was open last
        chooser.setVisibility(View.VISIBLE);
    }

    private void pick(Places.Place one) {
        home = one.address();
        kept.edit().putString("address", home).apply();
        chooser.setVisibility(View.GONE);
        fresh = true;
        opening();
        web.loadUrl(home + "/");
    }

    private TextView words(float size, ToIntFunction<Look> colour, List<Consumer<Look>> screen) {
        TextView text = new TextView(this);
        text.setTextSize(size);
        text.setGravity(Gravity.CENTER);
        screen.add(look -> text.setTextColor(colour.applyAsInt(look)));
        return text;
    }

    /** A shape that answers a finger, within its own rounded corners. */
    private RippleDrawable pressable(GradientDrawable shape, float corner) {
        GradientDrawable edge = new GradientDrawable();
        edge.setCornerRadius(dp(corner));
        edge.setColor(Color.WHITE);
        return new RippleDrawable(ColorStateList.valueOf(Color.TRANSPARENT), shape, edge);
    }

    /** The colour of that answer: a breath of the ink of the theme. */
    private static ColorStateList glow(Look look) { return ColorStateList.valueOf(look.ink() & 0x00FFFFFF | 0x2E000000); }

    /** A screen that can be scrolled when the phone is small, lies on its side, or shows its keyboard. */
    private ScrollView tall(LinearLayout box, List<Consumer<Look>> screen) {
        ScrollView all = new ScrollView(this);
        all.setFillViewport(true);
        all.setClickable(true);   // what lies under it gets no taps
        all.addView(box);
        all.setVisibility(View.GONE);
        screen.add(look -> all.setBackgroundColor(look.canvas()));
        return all;
    }

    /** As wide as is pleasant to read, and never wider than the screen. */
    private int width() { return Math.min(dp(300), getResources().getDisplayMetrics().widthPixels - dp(56)); }

    private Button button(boolean first) {
        Button button = new Button(this);
        button.setAllCaps(false);
        button.setTextSize(16);
        button.setPadding(dp(28), 0, dp(28), 0);
        button.setStateListAnimator(null);
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(16));
        RippleDrawable pressed = pressable(shape, 16);
        button.setBackground(pressed);
        between.add(look -> {
            pressed.setColor(glow(look));
            shape.setColor(first ? look.accent() : Color.TRANSPARENT);
            button.setTextColor(first ? look.onAccent() : look.muted());
        });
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
        turn++;
        wear(between, looks.of(home, night()));
        card.animate().cancel();
        card.setAlpha(1);
        card.setVisibility(View.VISIBLE);
    }

    /** While nothing has come yet: the mark and one line, as the place that opens looks; after a while the reason it may take so long. */
    private void opening() {
        say(R.string.opening, R.string.away_more, false);
        places.stream().filter(place -> several() && place.address().equals(home)).findFirst().ifPresent(place -> line.setText(getString(R.string.opening_place, place.name())));
        more.setVisibility(View.GONE);
        go.setVisibility(View.GONE);
        other.setVisibility(View.GONE);
        gone = unsafe = false;
        quiet();
        later.postDelayed(slow, SLOW_MS);
    }

    /** Says what is wrong, and goes on trying behind it: a VPN that comes on, or a server that starts, needs no tap. */
    private void away(int title, int text) {
        if (unsafe) return;   // a certificate that is not right does not get better by asking again
        quiet();
        if (!gone) say(title, text, false);
        gone = true;
        unsafe = title == R.string.unsafe;
        if (!unsafe) later.postDelayed(again, AGAIN_MS);
    }

    /** Takes the screen in between away once there is something to see behind it, and in any case when patience runs out. */
    private void lift() {
        int mine = turn;
        later.postDelayed(() -> { if (mine == turn) reveal(); }, PATIENCE_MS);
        peek(mine);
    }

    private void peek(int mine) {
        web.evaluateJavascript(ARRIVED, arrived -> {
            if (mine != turn) return;
            if (!"true".equals(arrived)) { later.postDelayed(() -> { if (mine == turn) peek(mine); }, PEEK_MS); return; }
            learn(look -> {
                if (mine != turn) return;
                if (look != null) wear(between, look);   // it may have been changed on another device
                reveal();
            });
        });
    }

    /** The screen in between goes over into the page. */
    private void reveal() {
        turn++;
        card.animate().alpha(0).setDuration(FADE_MS).withEndAction(() -> { card.setVisibility(View.GONE); lookAtColours(); });
    }

    private void quiet() {
        later.removeCallbacks(slow);
        later.removeCallbacks(again);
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
        fresh |= !address.equals(home);
        home = address;
        kept.edit().putString("address", address).apply();
        getWindow().getInsetsController().hide(WindowInsets.Type.ime());
        start();
    }

    private void start() {
        opening();
        load();
    }

    /** Where one was, when that is in this Loci; else its start. */
    private void load() {
        String at = web.getUrl();
        web.loadUrl(at != null && Address.inside(home, at) ? at : home + "/");
    }

    // ---- the strips behind the clock and the gesture bar -----------------------------------------------------------

    /** Reads the pixels along both edges of the page as they are on the screen: right for a colour, a gradient or a picture. */
    private void lookAtColours() {
        later.removeCallbacks(look);
        later.postDelayed(look, LOOK_MS);
        if (!pageVisible() || web.getWidth() < EDGE || web.getHeight() < EDGE) return;
        int[] at = new int[2];
        web.getLocationInWindow(at);
        int right = at[0] + web.getWidth(), bottom = at[1] + web.getHeight();
        edge(new Rect(at[0], at[1] + 1, right, at[1] + 2), true);
        edge(new Rect(at[0], bottom - 2, right, bottom - 1), false);
    }

    private boolean pageVisible() { return card.getVisibility() != View.VISIBLE && chooser.getVisibility() != View.VISIBLE && full == null; }

    private void edge(Rect row, boolean top) {
        Bitmap pixels = Bitmap.createBitmap(EDGE, 1, Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(getWindow(), row, pixels, result -> {
                if (result != PixelCopy.SUCCESS || !pageVisible()) return;
                int[] colours = new int[EDGE];
                pixels.getPixels(colours, 0, EDGE, 0, 0, EDGE, 1);
                int colour = Bars.background(colours);
                bars.set(top ? colour : bars.top(), top ? bars.bottom() : colour);
                barLetters();
            }, later);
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
            if (web.canGoBack()) web.goBack(); else if (several()) leave(); else moveTaskToBack(true);
        });
    }

    /** Back to the choice, after the page said how it looks: at once when it does not say. */
    private void leave() {
        int mine = turn;
        learn(look -> { if (mine == turn) choose(); });
        later.postDelayed(() -> { if (mine == turn) choose(); }, 300);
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
            if (request.isForMainFrame() && expected(request.getUrl().toString())) away(R.string.away, R.string.away_more);
        }

        @Override
        public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
            handler.cancel();
            if (!expected(error.getUrl())) return;
            gone = false;
            away(R.string.unsafe, R.string.unsafe_more);
        }

        /** Of the place that is open, while neither the choice nor the question for an address is on the screen. */
        private boolean expected(String url) { return Address.inside(home, url) && chooser.getVisibility() != View.VISIBLE && entry.getVisibility() != View.VISIBLE; }

        /** The first picture of a page is there: of Loci, or the error page of the web view itself, which nobody has to see. */
        @Override
        public void onPageCommitVisible(WebView view, String url) { came(url); }

        private void came(String url) {
            if (!expected(url) || card.getVisibility() != View.VISIBLE) return;
            int mine = turn;
            web.evaluateJavascript("location.protocol", protocol -> {
                if (mine != turn || !"\"https:\"".equals(protocol)) return;
                quiet();
                gone = false;
                lift();
            });
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            if (fresh && Address.inside(home, url)) { view.clearHistory(); fresh = false; }
            came(url);   // a page that was restored does not always say that its first picture is there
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

    /** Day became night, or the other way around: the page sees to itself, the app's own screens change here. */
    @Override
    public void onConfigurationChanged(Configuration now) {
        super.onConfigurationChanged(now);
        if (chooser.getVisibility() == View.VISIBLE) wear(choice, looks.of(home, night()));
        else if (card.getVisibility() == View.VISIBLE) wear(between, looks.of(home, night()));
        else lookAtColours();
    }

    @Override
    protected void onPause() {
        if (pageVisible()) learn(look -> { });
        later.removeCallbacksAndMessages(null);
        paused = true;
        CookieManager.getInstance().flush();
        web.onPause();
        super.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        splash(looks.of(home, night()));
        lookAtColours();
        // What was waited for stopped with the screen: a place that was opening, or did not answer, is asked again.
        if (paused && card.getVisibility() == View.VISIBLE && entry.getVisibility() != View.VISIBLE) start();
        paused = false;
    }

    @Override
    protected void onDestroy() {
        later.removeCallbacksAndMessages(null);
        turn++;
        leaveFull();
        if (picking != null) picking.onReceiveValue(null);
        root.removeView(web);
        web.destroy();
        super.onDestroy();
    }
}
