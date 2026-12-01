import * as React from 'react';

import { cn } from '@/lib/utils';

/** A styled native <select>: keyboard, screen-reader and RTL behaviour come from the browser. */
function NativeSelect({ className, ...props }: React.ComponentProps<'select'>) {
  return (
    <select
      data-slot="native-select"
      className={cn(
        'h-9 w-full min-w-0 rounded-md border border-input bg-background px-2 py-1 text-base shadow-xs outline-none disabled:pointer-events-none disabled:opacity-50 md:text-sm',
        'focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50',
        className,
      )}
      {...props}
    />
  );
}

export { NativeSelect };
