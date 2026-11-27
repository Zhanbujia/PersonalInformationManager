package com.shisui.app;

import android.os.Bundle;

import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        // 必须在 super.onCreate 之前注册，桥才能发现这个插件
        registerPlugin(PdfRendererPlugin.class);
        super.onCreate(savedInstanceState);
    }
}
