// Como o frete se divide entre as entregas de uma Carga com várias Paradas (#115). A conta é do servidor; quem publica, ou registra o Frete externo, ajusta com motivo.
import { Text } from 'react-native';

import { Campo } from './componentes';
import { dinheiro, noCampo } from './dinheiro';
import { quilometros, quilos, real, type LinhaDaDivisao } from './frete';
import { nomeDaParada, Parte } from './parada';
import { botoes, e, Placa } from './pecas';

export type Ajustes = Record<string, { valor: string; ajuste_motivo: string }>;
export const chaveDe = (x: { coleta: number; entrega: number }) => `${x.coleta}:${x.entrega}`;

/** As linhas ajustadas, como o servidor as recebe. */
export const doAjuste = (linhas: LinhaDaDivisao[], ajustes: Ajustes) =>
  linhas.flatMap((x) => {
    const { valor, ajuste_motivo } = ajustes[chaveDe(x)] ?? { valor: '', ajuste_motivo: '' };
    return valor.trim() || ajuste_motivo.trim() ? [{ coleta: x.coleta, entrega: x.entrega, valor: dinheiro(valor), ajuste_motivo }] : [];
  });
/** Os ajustes que a Carga já tem, para mostrar no formulário. */
export const osAjustes = (linhas: LinhaDaDivisao[]): Ajustes =>
  Object.fromEntries(linhas.filter((x) => x.ajuste_motivo).map((x) => [chaveDe(x), { valor: noCampo(x.valor), ajuste_motivo: x.ajuste_motivo! }]));

/** O que pode ir de cada coleta para cada entrega. A `chave` conta de zero; a `coleta` e a `entrega` são a ordem da Parada. */
export const osPares = (coletas: number, entregas: number) =>
  Array.from({ length: coletas * entregas }, (_, n) => [Math.floor(n / entregas), n % entregas]).map(([c, i]) => ({ chave: `${c}:${i}`, coleta: c + 1, entrega: coletas + i + 1 }));
/** As linhas que têm peso, com o ajuste de cada uma, como o servidor as recebe. */
export const comPeso = (pares: ReturnType<typeof osPares>, pesos: Record<string, string>, ajustes: Ajustes) =>
  pares.flatMap((x) => {
    const peso_kg = dinheiro(pesos[x.chave] ?? '').trim();
    const [ajuste] = doAjuste([{ ...x, peso_kg: 0, distancia_km: 0, valor: 0 }], ajustes);
    return peso_kg ? [{ ...ajuste, coleta: x.coleta, entrega: x.entrega, peso_kg }] : [];
  });

type DosPesos = { coletas: number; entregas: number; pesos: Record<string, string>; mudar: (pesos: Record<string, string>) => void };
export const PesoDasEntregas = ({ coletas, entregas, pesos, mudar }: DosPesos) => (
  <>
    <Parte titulo="Peso de cada entrega" />
    {coletas > 1 && <Text style={e.apoio}>Deixe em branco o que uma coleta não manda para uma entrega.</Text>}
    {osPares(coletas, entregas).map((x) => (
      <Campo
        key={x.chave} e={botoes} formato="numero" valor={pesos[x.chave] ?? ''} mudar={(v) => mudar({ ...pesos, [x.chave]: v })}
        rotulo={`Peso (kg)${coletas > 1 ? ` da coleta ${x.coleta}` : ''} para a ${nomeDaParada('entrega', entregas, x.entrega - coletas - 1)}`}
      />
    ))}
  </>
);

type Props = { linhas: LinhaDaDivisao[]; paradas: { municipio: string; uf: string }[]; ajustes?: Ajustes; mudar?: (a: Ajustes) => void };
export function Divisao({ linhas, paradas, ajustes = {}, mudar }: Props) {
  if (!linhas.length) return null;
  const nome = (ordem: number) => `${paradas[ordem - 1]?.municipio}/${paradas[ordem - 1]?.uf}`;
  return (
    <Placa titulo="Divisão do valor entre as entregas">
      <Text style={e.apoio}>Pelo peso vezes a distância de cada entrega. Cada linha é um CT-e.</Text>
      {linhas.map((x) => {
        const rota = `${nome(x.coleta)} (Parada ${x.coleta}) para ${nome(x.entrega)} (Parada ${x.entrega})`;
        return (
          <Text key={chaveDe(x)} style={e.texto}>
            {`${rota}: ${quilos(x.peso_kg)}, ${quilometros(x.distancia_km)}, ${real(x.valor)}.${x.ajuste_motivo ? ` Ajustado: ${x.ajuste_motivo}.` : ''}`}
          </Text>
        );
      })}
      {!!mudar && (
        <>
          <Text style={e.apoio}>Para mudar a parte de uma entrega, escreva o valor e o motivo. O resto se divide entre as outras. Em branco, vale a conta.</Text>
          {linhas.map((x) => {
            const chave = chaveDe(x);
            const ajuste = ajustes[chave] ?? { valor: '', ajuste_motivo: '' };
            const qual = `da Parada ${x.coleta} para a ${x.entrega}`;
            return [
              <Campo key={`${chave}v`} e={botoes} rotulo={`Valor ajustado ${qual} (R$)`} formato="dinheiro" valor={ajuste.valor} mudar={(valor) => mudar({ ...ajustes, [chave]: { ...ajuste, valor } })} />,
              <Campo key={`${chave}m`} e={botoes} rotulo={`Motivo do ajuste ${qual}`} valor={ajuste.ajuste_motivo} mudar={(ajuste_motivo) => mudar({ ...ajustes, [chave]: { ...ajuste, ajuste_motivo } })} />,
            ];
          })}
        </>
      )}
    </Placa>
  );
}
