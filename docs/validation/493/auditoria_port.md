# Auditoría del port Fraktal (2012 y 2018) — incidencia #493

Busca el patrón que causó #493 y #450: una expresión `a / b^x` del MATLAB
portada como `(a / b).powf(x)`, y cualquier otra diferencia de precedencia
respecto del `.m` original.

**Método.** Para cada expresión con división y exponente en
`granulated_2012.rs` y `voxel_2018.rs` se localiza su línea en
`matlab_reference/fraktal/buscafractal2012.m` o `buscafractal2018.m` y se
leen los paréntesis cierre a cierre. No se compara "lo que la fórmula
debería decir": se compara el texto.

**Resultado: 11 sitios revisados, 1 erróneo (el de esta incidencia, ya
corregido) y 1 diferencia reseñable que NO es un error del port.**

## Tabla

| Rust (archivo:línea) | MATLAB (archivo:línea) | Veredicto | Acción |
| --- | --- | --- | --- |
| `granulated_2012.rs:192` — `Ckf` (línea tras el fix; antes `:178`) | `buscafractal2012.m:26-32` | **ERRÓNEO**: el `^(3/2)` envolvía el cociente; en el `.m` el paréntesis del numerador cierra antes de la división | Corregido en esta incidencia (#493) |
| `granulated_2012.rs:115` — `Akf` | `buscafractal2012.m:13-15` | Correcto: aquí el `^(-1/2)` **sí** envuelve el cociente — los paréntesis cierran tras el denominador en la línea 15 | Ninguna |
| `granulated_2012.rs:131` — `Bkf` | `buscafractal2012.m:17-21` | Correcto: división simple, sin exponente externo | Ninguna |
| `granulated_2012.rs:98` — `gamma` | `buscafractal2012.m:11` | Correcto: `5/4*(1-1/delta)^2/(2-1/delta)`, el `^2` afecta solo al paréntesis | Ninguna |
| `granulated_2012.rs:137` — `in` | `buscafractal2012.m:24` | Correcto: los dos `^(1/3)` y `^(-1/3)` aplican al mismo paréntesis que en el `.m` | Ninguna |
| `granulated_2012.rs:217-218` — `Azp`, `Bzp` | `buscafractal2012.m:41` | Correcto | Ninguna |
| `granulated_2012.rs:219` — `zp(df)` | `buscafractal2012.m:85` (y 48, 55, 64) | Correcto, incluido el exponente anidado `(((df-1)/2)^m)` | Ninguna — ver la nota de abajo |
| `granulated_2012.rs:328-329` — objetivo | `buscafractal2012.m:49, 56, 65` (el que gobierna la bisección; la línea 86 es el `fun` del `fminbnd` de respaldo, con la misma forma) | Correcto: en el `.m` el paréntesis envuelve el cociente, `(Ap/Apo)^zp` | Ninguna |
| `granulated_2012.rs:373` — `npo` tras converger | `buscafractal2012.m` (`npodf=kfc*(dp/dpo)^dfc`) | Correcto | Ninguna |
| `voxel_2018.rs:22` — `Akf` | `buscafractal2018.m:10` | Correcto: `1/(2*((1/6*(1/2+1/nvox^2))^(1/2)))` | Ninguna |
| `voxel_2018.rs:46,48` — `Azp`, `Bzp` | `buscafractal2018.m:16,18` | Correcto | Ninguna |
| `voxel_2018.rs:124-125` — objetivo | `buscafractal2018.m:54` | Correcto: `(Ap/(lvox^2))^zp`, el paréntesis envuelve el cociente | Ninguna |

## Una diferencia que conviene conocer, y que no es un fallo del port

`buscafractal2012.m` define `zp` de **dos formas distintas dentro del mismo
archivo**:

```matlab
% líneas 48, 55, 64 — durante la bisección
zpa = Azp-1 + (Bzp+1-Azp)^(((dfa-1)/2)^m);

% línea 92 — al calcular fun_aprox, tras converger
zpc = (Bzp-1) + (Azp+1-Bzp)^(((dfc-1)/2)^m);
```

`Azp` y `Bzp` están intercambiados en la segunda. El port usa la primera
forma en todas partes, que es la que gobierna la solución; la línea 92 solo
afecta al residuo informado (`fun_aprox`), no a `Df` ni a `kf`.

**Veredicto:** el port es coherente consigo mismo y con la forma que
resuelve. La inconsistencia está en el `.m`. **No se ha cambiado nada**: si
la línea 92 es intencionada, el residuo que informamos difiere del de
MATLAB en los casos convergidos; si es una errata del original, copiarla
sería propagar un fallo. Esto merece decisión del propietario y, si procede,
incidencia aparte.

## Qué no cubre esta auditoría

- `fractal/kf_analytic.rs` (modo cuboctaedro): declarado fuera de alcance en
  #493 por el propio informe; por lectura parece tener una inconsistencia de
  unidades y su única prueba comprueba que el resultado sea positivo.
- Los `.m` de la familia `dimfrac*`, que orquestan las llamadas pero no
  contienen las expresiones cerradas auditadas aquí.
