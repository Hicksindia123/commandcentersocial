import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getCachedRecord, setCachedRecord } from "@/services/indexedDbCache";

export function useCachedAnalytics<T>(
  cacheKey: string,
  fetcher: () => Promise<T>,
  ttlMs: number = 5 * 60 * 1000
) {
  const [warmCache, setWarmCache] = useState<{
    data: T;
    cachedAt: number;
    isStale: boolean;
  } | null>(null);

  useEffect(() => {
    let active = true;
    getCachedRecord<T>(cacheKey).then((entry) => {
      if (active && entry) {
        setWarmCache(entry);
      }
    });
    return () => {
      active = false;
    };
  }, [cacheKey]);

  const query = useQuery<T>({
    queryKey: [cacheKey],
    queryFn: async () => {
      const fresh = await fetcher();
      await setCachedRecord(cacheKey, fresh, ttlMs);
      setWarmCache({ data: fresh, cachedAt: Date.now(), isStale: false });
      return fresh;
    },
    staleTime: ttlMs,
  });

  const resolvedData = query.data ?? warmCache?.data;
  const isFromCache = !query.data && Boolean(warmCache?.data);

  return {
    data: resolvedData,
    isLoading: query.isLoading && !warmCache?.data,
    isFetching: query.isFetching,
    isFromCache,
    cachedAt: warmCache?.cachedAt ?? null,
    isCacheStale: warmCache?.isStale ?? false,
    error: query.error,
    refetch: query.refetch,
  };
}
