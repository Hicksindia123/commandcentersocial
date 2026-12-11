import React, { createContext, useContext, useState } from "react";
import type { DateFilterState } from "@/types/api";

interface DateFilterContextValue {
  filter: DateFilterState;
  setFilter: React.Dispatch<React.SetStateAction<DateFilterState>>;
  globalSearch: string;
  setGlobalSearch: React.Dispatch<React.SetStateAction<string>>;
}

const DateFilterContext = createContext<DateFilterContextValue | undefined>(undefined);

export function DateFilterProvider({ children }: { children: React.ReactNode }) {
  const [filter, setFilter] = useState<DateFilterState>({ preset: "last_30_days" });
  const [globalSearch, setGlobalSearch] = useState<string>("");

  return (
    <DateFilterContext.Provider value={{ filter, setFilter, globalSearch, setGlobalSearch }}>
      {children}
    </DateFilterContext.Provider>
  );
}

export function useDateFilter(): DateFilterContextValue {
  const ctx = useContext(DateFilterContext);
  if (!ctx) {
    throw new Error("useDateFilter must be used inside DateFilterProvider");
  }
  return ctx;
}
