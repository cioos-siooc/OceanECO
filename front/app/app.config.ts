export default defineAppConfig({
  ui: {
    // Defined in assets/css/main.css (the v2 "Instrument" tokens). Primary is
    // graphite too; main.css sets --ui-primary to a bright neutral, so the
    // chrome carries no hue and colour always means data.
    colors: {
      primary: 'graphite',
      neutral: 'graphite',
    },
    // Buttons are neutral unless a caller asks for `primary` (the main action
    // of a dialog, say), so the bright primary keeps meaning "selected".
    button: {
      defaultVariants: {
        color: 'neutral',
      },
    },
    // Hints are often a sentence or more: wrap them (and honour \n) instead of
    // the default one-line, truncated 24 px pill.
    tooltip: {
      slots: {
        content: 'h-auto max-w-80',
        text: 'text-clip whitespace-pre-line',
      },
    },
  },
})
