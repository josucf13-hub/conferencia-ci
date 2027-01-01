import { Aviso } from './pecas';

/** O que o servidor diz da Carga que a Empresa de teste publicou. Só existe em site de teste. */
export type DeTeste = { situacao: string; longe: string; averbacao: string; equipe: string } | null;

/** `viagem`: o que só serve na estrada, a distância antes do Cheguei e a averbação para a Nota. */
export const SeloDeTeste = ({ teste, viagem }: { teste?: DeTeste; viagem?: { chegou: boolean } }) =>
  teste ? (
    <Aviso
      tom="info"
      texto={[
        `Empresa de teste: ${teste.situacao}.`,
        teste.equipe,
        ...(viagem ? [...(viagem.chegou ? [] : [teste.longe]), `Número de averbação para usar na Nota: ${teste.averbacao}.`] : []),
      ].join(' ')}
    />
  ) : null;
