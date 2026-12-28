/** Times of the backups in the app's language: the hour of one, its day, both. */
const locale = (lang: string) => (lang.startsWith('zh') ? 'zh-CN' : 'en-US');
export const hourOf = (iso: string, lang: string) => new Date(iso).toLocaleTimeString(locale(lang), { hour: '2-digit', minute: '2-digit', hour12: false });
export const dayOf = (iso: string, lang: string) => new Date(iso).toLocaleDateString(locale(lang), { month: 'short', day: 'numeric', weekday: 'short' });
export const momentOf = (iso: string, lang: string) => {
  const today = new Date(iso).toDateString() === new Date().toDateString();
  return today ? hourOf(iso, lang) : `${dayOf(iso, lang)} ${hourOf(iso, lang)}`;
};
