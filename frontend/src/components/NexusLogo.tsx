export function NexusLogo({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      {/* Left vertical pillar of the interlocking N */}
      <path
        d="M5 26V7.5C5 6.12 6.12 5 7.5 5H9.5C10.42 5 11.27 5.5 11.71 6.3L18.5 18.5V6H22.5V24.5C22.5 25.88 21.38 27 20 27H18C17.08 27 16.23 26.5 15.79 25.7L9 13.5V26H5Z"
        fill="currentColor"
      />
      {/* Interlocking diagonal indigo ribbon */}
      <path
        d="M11.71 6.3L22.5 25.7V17.5L15.79 5.5C15.35 4.7 14.5 4.2 13.58 4.2H11.5L11.71 6.3Z"
        fill="#4338CA"
        opacity="0.9"
      />
      {/* Right vertical accent pillar */}
      <rect x="23.5" y="5" width="3.5" height="22" rx="1.75" fill="currentColor" />
    </svg>
  );
}
