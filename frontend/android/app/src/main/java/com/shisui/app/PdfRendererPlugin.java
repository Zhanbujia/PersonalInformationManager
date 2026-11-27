package com.shisui.app;

import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.pdf.PdfRenderer;
import android.os.ParcelFileDescriptor;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 原生 PDF 预览：用系统自带 PdfRenderer 把指定页渲染成 PNG。
 *
 * 为什么不让 WebView 直接显示：Android WebView 是 Chromium 内核但被移除了
 * PDF 查看器插件，iframe 指向 PDF 只会白屏。系统 PdfRenderer 从 API 21 起就有，
 * 渲染快、内存可控，且不需要第三方解析库。
 *
 * 用法（配合 JS 侧 src/native/pdf.ts）：
 *   open({path})                 -> { docId, pageCount, pageWidth, pageHeight }
 *   renderPage({docId,page,scale}) -> { uri, width, height }   // uri 为 file:// 绝对路径
 *   close({docId})               -> {}
 *
 * 打开带密码的 PDF 会 reject "PASSWORD"，由 JS 层决定是否降级到 pdf.js。
 */
@CapacitorPlugin(name = "PdfRenderer")
public class PdfRendererPlugin extends Plugin {

    private static final String ERR_PASSWORD = "PASSWORD";
    private static final String ERR_IO = "IO";
    private static final String ERR_STATE = "STATE";

    /** 一份已打开的文档：渲染器、来源文件、它渲染出来的所有页图 */
    private static class Doc {
        PdfRenderer renderer;
        ParcelFileDescriptor pfd;
        File source;
        final List<File> pageFiles = new ArrayList<>();
    }

    private final ConcurrentHashMap<String, Doc> docs = new ConcurrentHashMap<>();

    /** Filesystem 插件给的可能是 file:// 或 content://，统一转成本地文件 */
    private File resolveLocal(String raw) throws IOException {
        if (raw == null || raw.isEmpty()) throw new IOException("path is empty");
        String p = raw;
        if (p.startsWith("file://")) p = p.substring("file://".length());
        if (p.startsWith("content://")) {
            File tmp = File.createTempFile("pdfsrc-", ".pdf", getContext().getCacheDir());
            try (InputStream in = getContext().getContentResolver().openInputStream(android.net.Uri.parse(raw));
                 OutputStream out = new FileOutputStream(tmp)) {
                if (in == null) throw new IOException("cannot open content uri");
                byte[] buf = new byte[64 * 1024];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            }
            return tmp;
        }
        return new File(p);
    }

    @PluginMethod
    public void open(PluginCall call) {
        String raw = call.getString("path");
        if (raw == null || raw.isEmpty()) {
            call.reject("path is required", ERR_STATE);
            return;
        }
        File src;
        try {
            src = resolveLocal(raw);
        } catch (IOException e) {
            call.reject("cannot resolve path: " + e.getMessage(), ERR_IO);
            return;
        }
        try {
            ParcelFileDescriptor pfd = ParcelFileDescriptor.open(src, ParcelFileDescriptor.MODE_READ_ONLY);
            PdfRenderer renderer = new PdfRenderer(pfd);
            try {
                PdfRenderer.Page first = renderer.openPage(0);
                int pw;
                int ph;
                try {
                    pw = first.getWidth();
                    ph = first.getHeight();
                } finally {
                    first.close();
                }
                String docId = UUID.randomUUID().toString();
                Doc doc = new Doc();
                doc.renderer = renderer;
                doc.pfd = pfd;
                doc.source = src;
                docs.put(docId, doc);
                JSObject ret = new JSObject();
                ret.put("docId", docId);
                ret.put("pageCount", renderer.getPageCount());
                ret.put("pageWidth", pw);
                ret.put("pageHeight", ph);
                call.resolve(ret);
            } catch (Exception e) {
                // 打开失败要立刻释放，避免描述符泄漏
                try { renderer.close(); } catch (Exception ignored) { }
                try { pfd.close(); } catch (IOException ignored) { }
                throw e;
            }
        } catch (SecurityException e) {
            // PdfRenderer 对加密文档抛 SecurityException
            call.reject("password protected", ERR_PASSWORD);
        } catch (IOException e) {
            call.reject("cannot open pdf: " + e.getMessage(), ERR_IO);
        }
    }

    @PluginMethod
    public void renderPage(PluginCall call) {
        String docId = call.getString("docId");
        int page = call.getInt("page", 0);
        Double scaleD = call.getDouble("scale");
        float scale = scaleD != null ? scaleD.floatValue() : 2.0f;
        Doc doc = docs.get(docId);
        if (doc == null || doc.renderer == null) {
            call.reject("document not open", ERR_STATE);
            return;
        }
        if (page < 0 || page >= doc.renderer.getPageCount()) {
            call.reject("page out of range", ERR_STATE);
            return;
        }
        synchronized (doc) {
            try {
                File outDir = new File(getContext().getCacheDir(), "pdf-pages");
                if (!outDir.exists()) outDir.mkdirs();
                File out = new File(outDir, docId + "-p" + page + ".png");
                // 同一页重渲染时先删旧图，避免读到半写的文件
                out.delete();
                PdfRenderer.Page p = doc.renderer.openPage(page);
                try {
                    int w = Math.round(p.getWidth() * scale);
                    int h = Math.round(p.getHeight() * scale);
                    Bitmap bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
                    // 先铺白底：透明背景的 PDF 直接渲染会变黑
                    bmp.eraseColor(Color.WHITE);
                    p.render(bmp, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY);
                    try (FileOutputStream fos = new FileOutputStream(out)) {
                        bmp.compress(Bitmap.CompressFormat.PNG, 100, fos);
                    }
                    bmp.recycle();
                    if (!doc.pageFiles.contains(out)) doc.pageFiles.add(out);
                    JSObject ret = new JSObject();
                    ret.put("uri", android.net.Uri.fromFile(out).toString());
                    ret.put("width", w);
                    ret.put("height", h);
                    call.resolve(ret);
                } finally {
                    p.close();
                }
            } catch (SecurityException e) {
                call.reject("password protected", ERR_PASSWORD);
            } catch (IOException | OutOfMemoryError e) {
                call.reject("render failed: " + e.getMessage(), ERR_IO);
            }
        }
    }

    @PluginMethod
    public void close(PluginCall call) {
        String docId = call.getString("docId");
        Doc doc = docs.remove(docId);
        if (doc != null) {
            synchronized (doc) {
                try {
                    if (doc.renderer != null) doc.renderer.close();
                } catch (Exception ignored) {
                }
                try {
                    if (doc.pfd != null) doc.pfd.close();
                } catch (IOException ignored) {
                }
                if (doc.source != null && doc.source.getName().startsWith("pdfsrc-")) doc.source.delete();
                for (File f : doc.pageFiles) f.delete();
                doc.pageFiles.clear();
            }
        }
        call.resolve();
    }
}
