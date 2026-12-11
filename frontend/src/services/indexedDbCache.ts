import { openDB, type IDBPDatabase } from "idb";

const DB_NAME = "hicks-command-centre-cache";
const STORE_NAME = "snapshots";
const DB_VERSION = 1;
const DEFAULT_TTL_MS = 5 * 60 * 1000; // 5 minutes

export interface CacheEntry<T = unknown> {
  key: string;
  data: T;
  cachedAt: number;
  expiresAt: number;
}

let dbPromise: Promise<IDBPDatabase> | null = null;

function getDb(): Promise<IDBPDatabase> {
  if (!dbPromise) {
    dbPromise = openDB(DB_NAME, DB_VERSION, {
      upgrade(db) {
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          db.createObjectStore(STORE_NAME, { keyPath: "key" });
        }
      },
    });
  }
  return dbPromise;
}

export async function getCachedRecord<T>(
  key: string
): Promise<{ data: T; cachedAt: number; isStale: boolean } | null> {
  try {
    const db = await getDb();
    const entry = (await db.get(STORE_NAME, key)) as CacheEntry<T> | undefined;
    if (!entry) return null;
    const isStale = Date.now() > entry.expiresAt;
    return {
      data: entry.data,
      cachedAt: entry.cachedAt,
      isStale,
    };
  } catch {
    return null;
  }
}

export async function setCachedRecord<T>(
  key: string,
  data: T,
  ttlMs: number = DEFAULT_TTL_MS
): Promise<void> {
  try {
    const db = await getDb();
    const now = Date.now();
    const entry: CacheEntry<T> = {
      key,
      data,
      cachedAt: now,
      expiresAt: now + ttlMs,
    };
    await db.put(STORE_NAME, entry);
  } catch {
    // IndexedDB failures degrade gracefully to network-only mode
  }
}

export async function invalidateCachePrefix(prefix: string): Promise<void> {
  try {
    const db = await getDb();
    const keys = await db.getAllKeys(STORE_NAME);
    const tx = db.transaction(STORE_NAME, "readwrite");
    for (const k of keys) {
      if (typeof k === "string" && k.startsWith(prefix)) {
        await tx.store.delete(k);
      }
    }
    await tx.done;
  } catch {
    // ignore cache clear errors
  }
}

export async function purgeExpiredCache(): Promise<void> {
  try {
    const db = await getDb();
    const now = Date.now();
    const all = (await db.getAll(STORE_NAME)) as CacheEntry[];
    const tx = db.transaction(STORE_NAME, "readwrite");
    for (const entry of all) {
      if (now > entry.expiresAt) {
        await tx.store.delete(entry.key);
      }
    }
    await tx.done;
  } catch {
    // ignore cleanup errors
  }
}

export async function clearAllBrowserCache(): Promise<void> {
  try {
    const db = await getDb();
    await db.clear(STORE_NAME);
  } catch {
    // ignore clear errors
  }
}
