"use client";

import { Search } from "lucide-react";
import { Button, Input } from "./ui/controls";

export function SearchBox({
  label,
  value,
  onSearch,
}: {
  label: string;
  value: string;
  onSearch: (value: string) => void;
}) {
  return (
    <form
      key={value}
      role="search"
      className="flex gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSearch(String(new FormData(e.currentTarget).get("q")).trim());
      }}
    >
      <Input
        name="q"
        type="search"
        aria-label={label}
        placeholder={label}
        defaultValue={value}
        className="w-56"
      />
      <Button type="submit" size="icon" aria-label="Search">
        <Search />
      </Button>
    </form>
  );
}
