// O repasse do Frete a um TAC (#114) nas telas do Frete fechado, da Viagem e da Carga.
import { View } from 'react-native';

import { chamar } from './api';
import { Botao, useAcao } from './componentes';
import { asPlacas, type Detalhe, type Repasse } from './frete';
import { Aviso, botoes, e, LinkTexto, Texto } from './pecas';

/** O que cada um vê: o Embarcador, quem leva; a Transportadora, também onde repassar; o TAC, que o Frete é um repasse. */
export function DoRepasse({ r, frete }: { r?: Repasse | null; frete: string }) {
  if (!r) return null;
  return (
    <View style={{ gap: 4 }}>
      {!!r.quem_leva && <Texto>{`Quem leva: ${r.quem_leva}, ${asPlacas(r.placas)}`}</Texto>}
      {!!r.da_transportadora && <Texto apoio>Este Frete é um repasse da Transportadora. Quem paga você é ela.</Texto>}
      {!!r.carga && <LinkTexto href={{ pathname: '/frete/carga', params: { c: r.carga } }} texto="Ver o repasse publicado" />}
      {!!r.pode && !r.carga && <LinkTexto href={{ pathname: '/frete/repasse', params: { f: frete } }} texto="Repassar a um TAC" />}
    </View>
  );
}

/** A Transportadora desiste do repasse enquanto ninguém fechou: volta a poder escolher um motorista dela. */
export function RetirarRepasse({ carga, depois }: { carga: Detalhe; depois: () => Promise<unknown> }) {
  const { erro, ocupado, agir } = useAcao();
  const retirar = () => agir(async () => { await chamar('rota.frete.repasse.retirar', { frete: carga.repasse_do_frete }); await depois(); });
  return (
    <View style={e.pilha}>
      <Texto>Esta Carga é o repasse de um Frete seu. O TAC não vê quanto você recebe, e o Embarcador não vê quanto você paga.</Texto>
      {['Publicada', 'Pausada'].includes(carga.situacao) && <Botao e={botoes} secundario texto="Retirar o repasse" ocupado={ocupado} acao={retirar} />}
      <Aviso texto={erro} />
    </View>
  );
}
