import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "有据可评 · 科研证据核验工作台",
  description: "以原文证据核查论文主张与审稿争议，辅助审慎、公平的科研判断。",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="zh-CN" suppressHydrationWarning><body suppressHydrationWarning>{children}</body></html>;
}
