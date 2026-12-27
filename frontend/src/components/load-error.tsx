export function LoadError({ message }: { message: string }) {
  return (
    <p role="alert" className="py-10 text-danger">
      {message}
    </p>
  );
}
