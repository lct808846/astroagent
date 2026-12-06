const closing = new WeakMap<HTMLDialogElement, Promise<void>>()

/** Animate the still-open dialog, then let the browser restore focus and emit close. */
export function closeDialogWithMotion(dialog?: HTMLDialogElement | null): Promise<void> {
  if (!dialog?.open) return Promise.resolve()
  const pending = closing.get(dialog)
  if (pending) return pending

  if (document.documentElement.dataset.motion === 'reduced'
    || typeof window.matchMedia !== 'function'
    || window.matchMedia('(prefers-reduced-motion: reduce)').matches
    || typeof dialog.getAnimations !== 'function') {
    dialog.close()
    return Promise.resolve()
  }

  // Resolve the opening style before applying the closing style on quick dismissals.
  window.getComputedStyle(dialog).getPropertyValue('opacity')
  dialog.dataset.dialogClosing = ''
  window.getComputedStyle(dialog).getPropertyValue('opacity')
  const transitions = dialog.getAnimations().filter(animation =>
    'transitionProperty' in animation && animation.transitionProperty === 'opacity',
  )
  const finished = Promise.allSettled(transitions.map(animation => animation.finished)).then(() => {
    if (dialog.open && dialog.isConnected) dialog.close()
  }).finally(() => {
    delete dialog.dataset.dialogClosing
    closing.delete(dialog)
  })
  closing.set(dialog, finished)
  return finished
}
