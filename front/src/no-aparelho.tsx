// "Guardadas neste aparelho" (o protótipo diz celular, mas a tela também abre no computador): as Notas que abrem sem internet (guardadas.ts).
import { CartoesDeNota, LinhaNota, type ResumoDaNota } from './pecas';

export function NoAparelho({ notas }: { notas: ResumoDaNota[] }) {
  if (!notas.length) return null;
  return (
    <CartoesDeNota titulo="Guardadas neste aparelho" sub="Estas abrem mesmo assim.">
      {notas.map((n) => <LinhaNota key={n.name} nota={n} />)}
    </CartoesDeNota>
  );
}
