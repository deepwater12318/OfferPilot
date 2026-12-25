/**
 * @file postcss.config.js
 * @description PostCSS 处理管道配置，启用 Tailwind CSS 编译与浏览器前缀自动补全。
 */
export default {
  plugins: {
    tailwindcss: {},
    autoprefixer: {},
  },
};
