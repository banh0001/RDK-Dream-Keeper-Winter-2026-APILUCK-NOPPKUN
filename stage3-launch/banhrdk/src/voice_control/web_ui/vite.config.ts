// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
import { defineConfig } from 'vite';

// npm run dev -> http://localhost:5173
// ส่งต่อ /ws, /rosbridge, URDF และ mesh ไปที่ web_server (https://localhost:8443) ที่รันด้วย ros2 launch
const backend = process.env.VOICE_BACKEND ?? 'https://localhost:8443';
const proxied = { target: backend, secure: false, changeOrigin: true };

export default defineConfig({
  base: '/',
  server: {
    host: true,
    port: 5173,
    proxy: {
      '/ws': { ...proxied, ws: true },
      '/rosbridge': { ...proxied, ws: true },
      '/robot_description': proxied,
      '/pkg': proxied,
      '/file': proxied,
      '/api': proxied,
      '/camera.jpg': proxied,
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    chunkSizeWarningLimit: 1500,
    // ชื่อไฟล์คงที่ (ไม่มี hash): colcon --symlink-install จะได้ไม่ค้างชื่อไฟล์เก่า
    rollupOptions: {
      // 2 หน้า: หน้าหุ่น (index.html) + Data Analyzer (analyzer.html)
      input: { index: 'index.html', analyzer: 'analyzer.html' },
      output: {
        entryFileNames: 'assets/[name].js',
        chunkFileNames: 'assets/[name].js',
        assetFileNames: 'assets/[name][extname]',
      },
    },
  },
});
