/**
 * @file tailwind.config.js
 * @description Tailwind CSS 样式扫描与主题扩展配置文件。
 */
export default {
  // 指定需要扫描原子类名的模板与源码路径
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: { extend: {} },
  plugins: [],
};
