interface BrandLogoProps {
  className?: string;
}

export function BrandLogo({ className = 'w-10 h-10' }: BrandLogoProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 64 64"
      fill="none"
      className={className}
      aria-label="法智合规 LegalGuard Logo"
    >
      <defs>
        <linearGradient id="lg-left-ui" x1="10" y1="8" x2="32" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#1E3A8A" />
          <stop offset="55%" stopColor="#0F2557" />
          <stop offset="100%" stopColor="#0B1A3C" />
        </linearGradient>
        <linearGradient id="lg-right-ui" x1="32" y1="6" x2="56" y2="56" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#2563EB" />
          <stop offset="55%" stopColor="#1D4ED8" />
          <stop offset="100%" stopColor="#1E40AF" />
        </linearGradient>
        <linearGradient id="lg-check-ui" x1="28" y1="42" x2="49" y2="23" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#06B6D4" />
          <stop offset="100%" stopColor="#10B981" />
        </linearGradient>
      </defs>
      <path
        d="M32 4.5L11.5 12.2C10.6 12.5 10 13.4 10 14.4V29.5C10 44.3 19.6 55.1 32 59.5V4.5Z"
        fill="url(#lg-left-ui)"
      />
      <path
        d="M32 4.5L52.5 12.2C53.4 12.5 54 13.4 54 14.4V29.5C54 44.3 44.4 55.1 32 59.5V4.5Z"
        fill="url(#lg-right-ui)"
      />
      <path d="M32 4.5L54 13.5L32 32V4.5Z" fill="#3B82F6" fillOpacity="0.28" />
      <path d="M32 4.5L10 13.5L32 32V4.5Z" fill="#60A5FA" fillOpacity="0.08" />
      <path
        d="M22.5 18H35.5L43 25.5V42.5C43 44.2 41.7 45.5 40 45.5H22.5C20.8 45.5 19.5 44.2 19.5 42.5V21C19.5 19.3 20.8 18 22.5 18Z"
        fill="#FFFFFF"
      />
      <path d="M35.5 18V23.8C35.5 24.7 36.3 25.5 37.2 25.5H43L35.5 18Z" fill="#1D4ED8" />
      <path d="M36.8 18.8L42.2 24.2H37.4C37.1 24.2 36.8 23.9 36.8 23.6V18.8Z" fill="#DBEAFE" />
      <path
        d="M27.5 34.5L32.8 39.8L44.8 27.8"
        stroke="url(#lg-check-ui)"
        strokeWidth="4.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M47.8 20.5L49 23.7L52.2 24.9L49 26.1L47.8 29.3L46.6 26.1L43.4 24.9L46.6 23.7L47.8 20.5Z"
        fill="#10B981"
      />
    </svg>
  );
}
