import Link from "next/link";

export default function NotFound() {
  return (
    <main className="grid min-h-dvh place-items-center p-6 text-center">
      <div>
        <h1 className="text-lg font-semibold">This page does not exist</h1>
        <Link href="/projects" className="mt-2 inline-block text-accent underline">
          Go to your projects
        </Link>
      </div>
    </main>
  );
}
