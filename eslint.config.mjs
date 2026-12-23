// ESLint flat config for the app's frontend (pantry/app/static)
export default [
  // Third-party library (zxing-wasm), bundled unmodified
  { ignores: ["pantry/app/static/vendor/**"] },
  {
    files: ["pantry/app/static/**/*.js"],
    languageOptions: {
      ecmaVersion: 2023,
      sourceType: "module",
      globals: {
        document: "readonly", window: "readonly", navigator: "readonly", 
        fetch: "readonly", setTimeout: "readonly", clearTimeout: "readonly", setInterval: "readonly",
        clearInterval: "readonly", encodeURIComponent: "readonly", Node: "readonly", console: "readonly",
        URL: "readonly", Image: "readonly", localStorage: "readonly", Intl: "readonly",
      },
    },
    rules: {
      "no-unused-vars": ["error", { varsIgnorePattern: "^_", args: "after-used" }],
      "no-undef": "error",
      eqeqeq: ["error", "smart"],
      "prefer-const": "error",
      "no-var": "error",
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-script-url": "error",
      "no-unreachable": "error",
      "no-empty": ["error", { allowEmptyCatch: true }],
      "consistent-return": "error",
      "no-shadow": "warn",
    },
  },
];
