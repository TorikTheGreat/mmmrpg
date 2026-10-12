# Manual de la campaña alpha

La historia de la campaña en LaTeX: el mundo, las facciones, la cronología y
las notas de diseño. El contenido jugable vive en los TOML de la carpeta de
arriba; este manual es la fuente narrativa de donde salen.

    latexmk           # compila con LuaLaTeX; el PDF queda en main.pdf (lo demás en build/)
    latexmk -pvc      # recompila sola cada vez que guardas
    latexmk -C        # borra lo generado

- `main.tex`: el documento; agrega aquí cada capítulo nuevo con
  `\input{capitulos/<archivo>}`.
- `preambulo.tex`: idioma, tipografía y las marcas propias (`\sala`, `\pnj`,
  `\faccion`, `\aventura`, `\flag`, y los recuadros `nota` y `pendiente`).
- `capitulos/`: un archivo por capítulo. `00-como-usar.tex` muestra las
  marcas; bórralo cuando empiece la historia.
