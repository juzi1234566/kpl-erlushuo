/** AI 输出里用 **……** 标出的关键信息（英雄名、关键操作、胜负手），渲染成粗体。
 *  只认粗体这一种标记——内容是给人读的赛评，不需要完整 Markdown。 */
export default function RichText({ text, className }: { text: string; className?: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return (
    <span className={className}>
      {parts.map((p, i) =>
        p.startsWith("**") && p.endsWith("**") && p.length > 4 ? (
          <strong key={i} className="font-semibold text-accent">
            {p.slice(2, -2)}
          </strong>
        ) : (
          p
        ),
      )}
    </span>
  );
}
