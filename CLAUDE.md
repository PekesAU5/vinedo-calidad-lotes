# Evaluador de calidad de lotes de vino

Flask + SQLite + modelo de scikit-learn. Ver `README.md` para correr el proyecto y `docs/adr/` para las decisiones de arquitectura.

## Seguridad (no negociable)

- Toda ruta y toda llamada a la API valida sesión y rol en el servidor (`auth.py`: `requiere_rol`, `vinedos_permitidos`). Ocultar botones no cuenta como control de acceso.
- SQL siempre parametrizado. Nada de `f"... {valor}"` dentro de una consulta.
- Sin `<script>` ni `style=""` en línea: la CSP es `'self'` estricta.
- Las peticiones que cambian datos envían `X-CSRF-Token`.

## UI/UX skills

Taste, a11y, bans, voice, and icon library for this project live in `.ux-profile.md`.
Run `setup-ui-ux-skills` again only to change those defaults.
Before UI or microcopy work, read `.ux-profile.md`, then the matching domain skill (page-patterns, viewports, forms, surfaces, loaders, empty-states, copy, motion).
Before creating a new page, read `page-patterns` and name the pattern. Do not write page markup until the pattern is named.
Layouts must pass `viewports` at 375px and 1280px.
Before finishing UI, run `ux-audit`.
