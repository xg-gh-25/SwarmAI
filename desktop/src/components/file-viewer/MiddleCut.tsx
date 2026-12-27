/**
 * MiddleCut — a path or file name that loses its middle, not its end, when there is no room:
 * two folders often differ in their first part, two files in their last.
 *
 * @exports MiddleCut
 */
const TAIL = 12;

export function MiddleCut({ text }: { text: string }) {
  const chars = [...text];
  if (chars.length <= TAIL * 2) return <span className="truncate">{text}</span>;
  return (
    <span className="flex min-w-0 whitespace-pre">
      <span className="truncate">{chars.slice(0, -TAIL).join('')}</span>
      <span className="shrink-0">{chars.slice(-TAIL).join('')}</span>
    </span>
  );
}
