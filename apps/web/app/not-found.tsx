import Link from "next/link";

export default function NotFound() {
  return (
    <main className="state empty" data-testid="not-found">
      <strong>Page not found</strong>
      <p>The security, prediction or event does not exist, or this account may not view it.</p>
      <Link href="/">Back to Monitor</Link>
    </main>
  );
}
