/** Demo reviews in localStorage, with a fallback for browsers that refuse storage. */
import { useCallback, useState, useSyncExternalStore } from 'react';
import { REVIEW_KEY, parseReviews, type LocalReview } from './domain/review.ts';

export interface ReviewStore {
  reviews: LocalReview[];
  persistent: boolean;
  add: (review: LocalReview) => void;
  clear: () => void;
}

function storage(): Storage | null {
  try {
    const probe = `${REVIEW_KEY}.probe`;
    window.localStorage.setItem(probe, '1');
    window.localStorage.removeItem(probe);
    return window.localStorage;
  } catch {
    return null;
  }
}

const subscribe = (notify: () => void) => {
  window.addEventListener('storage', notify); // Changes made in another tab.
  return () => window.removeEventListener('storage', notify);
};

export function useReviews(): ReviewStore {
  const [store] = useState(storage);
  const [memory, setMemory] = useState<string | null>(() => store?.getItem(REVIEW_KEY) ?? null);
  const outside = useSyncExternalStore(subscribe, () => store?.getItem(REVIEW_KEY) ?? null);
  const text = store ? outside : memory;
  const write = useCallback(
    (reviews: LocalReview[]) => {
      const next = JSON.stringify(reviews);
      try {
        store?.setItem(REVIEW_KEY, next);
      } catch {
        // A full store keeps the earlier reviews.
      }
      setMemory(next);
    },
    [store],
  );
  const reviews = parseReviews(text);
  return {
    reviews,
    persistent: !!store,
    add: (review) => write([...reviews, review]),
    clear: () => write([]),
  };
}
