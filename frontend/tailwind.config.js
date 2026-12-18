/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        stage: {
          bg: "#090D16",
          panel: "#111827",
          card: "#172033",
          border: "#253147",
        },
      },
    },
  },
  plugins: [],
};
