/* 中英双语的取词规则 —— 从 src/vlab/web/index.html 原样搬过来。
 *
 * 规则本身没变：
 *   · 界面上手写的中文配一份英文（t(zh, en)）
 *   · 报告里的策略/窗口自带中英两套名字（nm / nt）
 *   · 标的名称优先用报告里的 name_en
 *
 * EN 模式下"一个汉字都不许露"是硬要求
 * （由 scripts/verify_site.py 与 tests/test_parity.py 守着）。
 */

export function makeI18n(lang) {
  const zh = lang === "zh";
  return {
    lang,
    /** 界面上手写的一对文案 */
    t: (a, b) => (zh ? a : b),
    /** 报告对象的名字（label / label_en） */
    nm: (o) => (zh ? o.label : o.label_en || o.label),
    /** 报告对象的说明（note / note_en） */
    nt: (o) => (zh ? o.note : o.note_en || o.note),
    /** 标的名称（name / name_en） */
    assetName: (u) => (zh ? u.name || u.code : u.name_en || u.name || u.code),
  };
}
