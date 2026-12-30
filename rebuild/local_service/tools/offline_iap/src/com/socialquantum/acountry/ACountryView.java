package com.socialquantum.acountry;

import android.os.SystemClock;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;

/**
 * Megapolis 4.07 SurfaceView with desktop mouse scroll-wheel zoom bridge.
 *
 * Preserves all original SurfaceHolder / GL context / touch forwarding behavior,
 * translates PC mouse `ACTION_SCROLL` (`AXIS_VSCROLL`, forwarded by scrcpy) into
 * a smooth 2-finger pinch gesture centered on the cursor, and exposes a loopback-only
 * TCP bridge (127.0.0.1:16885) so the native Android Emulator window can drive the
 * exact same cursor-centered pinch zoom via `adb forward`.
 */
public class ACountryView extends SurfaceView implements SurfaceHolder.Callback {
    private static final int WHEEL_BRIDGE_PORT = 16885;
    private static final Object sBridgeLock = new Object();
    private static boolean sBridgeStarted = false;
    private static volatile ACountryView sActiveView = null;

    ACountry mActivity;
    boolean mCreatingDone;
    boolean mCreatingStarted;
    GameMain mGame;
    int mHeight;
    ACountryRenderer mRender;
    int mWidth;

    ACountryView(ACountry activity, GameMain game) {
        super(activity);
        this.mRender = null;
        this.mWidth = 0;
        this.mHeight = 0;
        this.mActivity = activity;
        SurfaceHolder androidHolder = getHolder();
        androidHolder.addCallback(this);
        this.mGame = game;
        androidHolder.setType(2);
        this.mCreatingStarted = false;
        this.mRender = new ACountryRenderer(this, this.mGame);
        sActiveView = this;
        ensureWheelBridgeStarted();
    }

    public void init() {
        Logger.info("ACountryView: init");
        this.mRender.init();
    }

    @Override
    public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {
        Logger.info("ACountryView: surfaceChanged " + holder.toString() + " format:" + format + " width: " + width + " height: " + height);
        if (!DisplayUtils.isDimentionsValid(this.mActivity, width, height)) {
            Logger.error("ACountryView: invalid dimensions");
            return;
        }
        if (this.mRender != null && this.mCreatingStarted) {
            try {
                if (this.mRender.createNewSurface()) {
                    makeCurrent();
                    this.mGame.surfaceCreated(holder);
                    this.mCreatingStarted = false;
                }
            } catch (Exception e) {
                Logger.error("ACountryView: createNewSurface exception: " + e.getMessage());
            }
        }
        if (this.mRender != null) {
            if (isReady()) {
                this.mGame.setParadigmAndScale(width, height);
                this.mRender.resize(width, height);
            }
            this.mWidth = width;
            this.mHeight = height;
            sActiveView = this;
            ensureWheelBridgeStarted();
        }
    }

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        Logger.info("ACountryView: surfaceCreated " + holder.toString());
        sActiveView = this;
        ensureWheelBridgeStarted();
        if (this.mCreatingStarted) {
            Logger.info("ACountryView: skip");
            return;
        }
        this.mCreatingStarted = true;
        try {
            if (this.mRender.createNewSurface()) {
                makeCurrent();
                this.mGame.surfaceCreated(holder);
                this.mCreatingStarted = false;
            }
        } catch (Exception e) {
            Logger.error("ACountryView: createNewSurface exception: " + e.getMessage());
        }
    }

    public void release() {
        Logger.info("ACountryView: release ");
        if (sActiveView == this) {
            sActiveView = null;
        }
        if (this.mRender != null) {
            this.mRender.deinit();
            this.mRender = null;
        }
    }

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) {
        Logger.info("ACountryView: surfaceDestroyed " + holder.toString());
        if (!this.mCreatingStarted) {
            if (this.mRender != null) {
                this.mRender.destroySurface();
            }
            this.mGame.surfaceDestroyed(holder);
            return;
        }
        Logger.info("ACountryView: skip");
    }

    class TouchRunnable implements Runnable {
        final MotionEvent m_event;
        public boolean result = false;

        public TouchRunnable(MotionEvent event) {
            this.m_event = event;
        }

        @Override
        public void run() {
            this.result = ACountryView.this.mGame.onTouchEvent(this.m_event);
        }
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        if (!isReady()) {
            return false;
        }
        TouchRunnable r = new TouchRunnable(event);
        runWithContext(r);
        return r.result;
    }

    @Override
    public boolean onGenericMotionEvent(MotionEvent event) {
        if (!isReady() || event == null) {
            return super.onGenericMotionEvent(event);
        }
        if (event.getActionMasked() == MotionEvent.ACTION_SCROLL) {
            float vscroll = event.getAxisValue(MotionEvent.AXIS_VSCROLL);
            if (Math.abs(vscroll) > 0.001f) {
                dispatchScrollZoom(event.getX(), event.getY(), vscroll);
                return true;
            }
        }
        return super.onGenericMotionEvent(event);
    }

    private static void ensureWheelBridgeStarted() {
        synchronized (sBridgeLock) {
            if (sBridgeStarted) {
                return;
            }
            sBridgeStarted = true;
            Thread t = new Thread(new Runnable() {
                @Override
                public void run() {
                    runWheelBridgeLoop();
                }
            }, "MegapolisWheelBridge");
            t.setDaemon(true);
            t.start();
        }
    }

    private static void runWheelBridgeLoop() {
        ServerSocket server = null;
        for (int attempt = 0; attempt < 5 && server == null; attempt++) {
            try {
                ServerSocket ss = new ServerSocket();
                ss.setReuseAddress(true);
                ss.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), WHEEL_BRIDGE_PORT));
                server = ss;
                Logger.info("ACountryView: wheel bridge listening on 127.0.0.1:" + WHEEL_BRIDGE_PORT);
            } catch (IOException e) {
                Logger.error("ACountryView: wheel bridge bind attempt " + attempt + " failed: " + e.getMessage());
                try {
                    Thread.sleep(1000L);
                } catch (InterruptedException ie) {
                    return;
                }
            }
        }
        if (server == null) {
            synchronized (sBridgeLock) {
                sBridgeStarted = false;
            }
            return;
        }
        while (true) {
            Socket client = null;
            try {
                client = server.accept();
                client.setTcpNoDelay(true);
                BufferedReader reader = new BufferedReader(new InputStreamReader(client.getInputStream(), "UTF-8"));
                OutputStream out = client.getOutputStream();
                String line;
                while ((line = reader.readLine()) != null) {
                    String trimmed = line.trim();
                    if (trimmed.length() == 0) {
                        continue;
                    }
                    if ("PING".equals(trimmed)) {
                        out.write("PONG\n".getBytes("UTF-8"));
                        out.flush();
                        continue;
                    }
                    handleWheelBridgeLine(trimmed);
                }
            } catch (Exception e) {
                // Client disconnected or malformed line; accept next connection cleanly.
            } finally {
                if (client != null) {
                    try {
                        client.close();
                    } catch (IOException ignored) {
                    }
                }
            }
        }
    }

    private static void handleWheelBridgeLine(String line) {
        String[] parts = line.split("\\s+");
        if (parts.length < 3) {
            return;
        }
        float nx;
        float ny;
        float vscroll;
        try {
            nx = Float.parseFloat(parts[0]);
            ny = Float.parseFloat(parts[1]);
            vscroll = Float.parseFloat(parts[2]);
        } catch (NumberFormatException e) {
            return;
        }
        if (Float.isNaN(nx) || Float.isNaN(ny) || Float.isNaN(vscroll)
                || Float.isInfinite(nx) || Float.isInfinite(ny) || Float.isInfinite(vscroll)) {
            return;
        }
        if (Math.abs(vscroll) <= 0.001f) {
            return;
        }
        final ACountryView view = sActiveView;
        if (view != null && view.isReady()) {
            final float fnx = nx;
            final float fny = ny;
            final float fvscroll = vscroll;
            view.post(new Runnable() {
                @Override
                public void run() {
                    if (view.isReady()) {
                        view.dispatchNormalizedScrollZoom(fnx, fny, fvscroll);
                    }
                }
            });
        }
    }

    private void dispatchNormalizedScrollZoom(float nx, float ny, float vscroll) {
        int vw = getWidth() > 0 ? getWidth() : (this.mWidth > 0 ? this.mWidth : 1920);
        int vh = getHeight() > 0 ? getHeight() : (this.mHeight > 0 ? this.mHeight : 1080);
        float cx = Math.max(0.0f, Math.min(1.0f, nx)) * ((float) vw);
        float cy = Math.max(0.0f, Math.min(1.0f, ny)) * ((float) vh);
        dispatchScrollZoom(cx, cy, vscroll);
    }

    private void dispatchScrollZoom(float rawX, float rawY, float vscroll) {
        int vw = getWidth() > 0 ? getWidth() : (this.mWidth > 0 ? this.mWidth : 1920);
        int vh = getHeight() > 0 ? getHeight() : (this.mHeight > 0 ? this.mHeight : 1080);
        final boolean zoomIn = vscroll > 0.0f;
        float scale = Math.max(1.0f, ((float) vw) / 1920.0f);
        float mag = Math.min(3.0f, Math.max(0.5f, Math.abs(vscroll)));
        final float startHalf = (zoomIn ? 140.0f : 230.0f) * scale;
        float stepDelta = 70.0f * scale * mag;
        final float endHalf = zoomIn
                ? Math.min(vw * 0.42f, startHalf + stepDelta)
                : Math.max(60.0f * scale, startHalf - stepDelta);
        float marginX = Math.max(startHalf, endHalf) + 20.0f;
        float marginY = 80.0f * scale;
        final float cx = Math.max(marginX, Math.min(vw - marginX, rawX));
        final float cy = Math.max(marginY, Math.min(vh - marginY, rawY));

        runWithContext(new Runnable() {
            @Override
            public void run() {
                long downTime = SystemClock.uptimeMillis();
                MotionEvent.PointerProperties p0 = new MotionEvent.PointerProperties();
                p0.id = 0;
                p0.toolType = MotionEvent.TOOL_TYPE_FINGER;
                MotionEvent.PointerProperties p1 = new MotionEvent.PointerProperties();
                p1.id = 1;
                p1.toolType = MotionEvent.TOOL_TYPE_FINGER;

                MotionEvent.PointerProperties[] oneProp = new MotionEvent.PointerProperties[] { p0 };
                MotionEvent.PointerProperties[] twoProps = new MotionEvent.PointerProperties[] { p0, p1 };

                MotionEvent.PointerCoords c0 = new MotionEvent.PointerCoords();
                c0.pressure = 1.0f;
                c0.size = 1.0f;
                MotionEvent.PointerCoords c1 = new MotionEvent.PointerCoords();
                c1.pressure = 1.0f;
                c1.size = 1.0f;

                MotionEvent.PointerCoords[] oneCoord = new MotionEvent.PointerCoords[] { c0 };
                MotionEvent.PointerCoords[] twoCoords = new MotionEvent.PointerCoords[] { c0, c1 };

                c0.x = cx - startHalf;
                c0.y = cy;
                c1.x = cx + startHalf;
                c1.y = cy;

                emit(downTime, downTime, MotionEvent.ACTION_DOWN, 1, oneProp, oneCoord);
                emit(downTime, downTime + 8L, MotionEvent.ACTION_POINTER_DOWN | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT), 2, twoProps, twoCoords);

                final int steps = 4;
                for (int i = 1; i <= steps; i++) {
                    float t = ((float) i) / ((float) steps);
                    float half = startHalf + (endHalf - startHalf) * t;
                    c0.x = cx - half;
                    c0.y = cy;
                    c1.x = cx + half;
                    c1.y = cy;
                    emit(downTime, downTime + 8L + (i * 12L), MotionEvent.ACTION_MOVE, 2, twoProps, twoCoords);
                }

                c0.x = cx - endHalf;
                c0.y = cy;
                c1.x = cx + endHalf;
                c1.y = cy;
                emit(downTime, downTime + 70L, MotionEvent.ACTION_POINTER_UP | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT), 2, twoProps, twoCoords);
                emit(downTime, downTime + 78L, MotionEvent.ACTION_UP, 1, oneProp, oneCoord);
            }
        });
    }

    private void emit(
            long downTime,
            long eventTime,
            int action,
            int pointerCount,
            MotionEvent.PointerProperties[] props,
            MotionEvent.PointerCoords[] coords) {
        MotionEvent ev = MotionEvent.obtain(
                downTime,
                eventTime,
                action,
                pointerCount,
                props,
                coords,
                0,
                0,
                1.0f,
                1.0f,
                0,
                0,
                InputDevice.SOURCE_TOUCHSCREEN,
                0);
        try {
            this.mGame.onTouchEvent(ev);
        } finally {
            ev.recycle();
        }
    }

    public void swap() {
        if (isReady()) {
            this.mRender.swap();
        }
    }

    public void makeCurrent() {
        if (isReady() && this.mRender != null) {
            this.mRender.makeCurrent();
        }
    }

    public void runWithContext(Runnable r) {
        if (this.mRender != null) {
            this.mRender.runWithContext(r);
        }
    }

    public boolean isReady() {
        if (this.mRender == null) {
            return false;
        }
        return this.mRender.isReady();
    }
}
