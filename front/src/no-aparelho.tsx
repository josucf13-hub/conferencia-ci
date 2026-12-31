// "Guardadas neste aparelho" (o protótipo diz celular, mas a tela também abre no computador): as Notas que abrem sem internet (guardadas.ts).
import { LinhaNota, Lista, Placa, Texto, type ResumoDaNota } from './pecas';

export function NoAparelho({ notas }: { notas: ResumoDaNota[] }) {
  if (!notas.length) return null;
  return (
    <Placa titulo="Guardadas neste aparelho">
      <Texto apoio>Estas abrem mesmo assim.</Texto>
      <Lista>{notas.map((n) => <LinhaNota key={n.name} nota={n} />)}</Lista>
    </Placa>
  );
}
