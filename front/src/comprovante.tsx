// O comprovante da entrega na tela da Viagem (#102): o que o canhoto pede de quem dirige, e o convite ao destinatário.
import { useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { escolherArquivo } from './arquivo';
import { Botao, Campo, useAcao } from './componentes';
import { quando } from './frete';
import { Aviso, botoes, e } from './pecas';
import type { ParadaDaViagem, Viagem } from './viagem';

const API = 'rota.frete.recebedor.';
export type Quem = { nome: string; cpf_inicio: string };

/** O nome e os 3 primeiros números do CPF, antes da foto. O resto do CPF o app não pede. */
export function QuemRecebeu({ depois, cancelar }: { depois: (q: Quem) => void; cancelar: () => void }) {
  const [quem, setQuem] = useState<Quem>({ nome: '', cpf_inicio: '' });
  const [erro, setErro] = useState('');
  const seguir = () => {
    if (quem.nome.trim().length < 3) return setErro('Escreva o nome de quem recebeu, como está no canhoto.');
    if (!/^\d{3}$/.test(quem.cpf_inicio)) return setErro('Escreva os 3 primeiros números do CPF de quem recebeu.');
    depois({ ...quem, nome: quem.nome.trim() });
  };
  return (
    <View style={{ gap: 14 }}>
      <Text style={e.apoio}>Peça a quem recebeu para assinar o canhoto. Depois da foto, confira se dá para ler.</Text>
      <Campo e={botoes} rotulo="Nome de quem recebeu" valor={quem.nome} mudar={(nome) => setQuem({ ...quem, nome })} autoCapitalize="words" maxLength={140} />
      <Campo e={botoes} rotulo="3 primeiros números do CPF" valor={quem.cpf_inicio} mudar={(t) => setQuem({ ...quem, cpf_inicio: t.replace(/\D/g, '').slice(0, 3) })} inputMode="numeric" maxLength={3} />
      <Aviso texto={erro} />
      <Botao e={botoes} texto="Fotografar o canhoto" acao={seguir} />
      <Botao secundario e={botoes} texto="Voltar" acao={cancelar} />
    </View>
  );
}

/** O destinatário no app: a Empresa manda o XML da NF-e, e os dois lados pedem outro link. */
export function ConviteDoRecebedor({ v, p, depois }: { v: Viagem; p: ParadaDaViagem; depois: () => Promise<unknown> }) {
  const { erro, ocupado, agir } = useAcao();
  if (!v.carga || p.tipo !== 'Entrega' || p.saida || p.confirmacao) return null; // no Frete externo (#107) ninguém de fora confirma
  const c = p.recebedor;
  const naoEnvia = v.dirijo || !!v.repasse?.da_transportadora; // no repasse (#114) o XML é do Embarcador
  const enviar = () => agir(async () => {
    const xml = await escolherArquivo();
    if (!xml) return;
    await chamar(`${API}enviar_nfe`, { viagem: v.name, parada: p.parada, arquivo: xml.base64 });
    await depois();
  });
  const reenviar = () => agir(async () => {
    await chamar(`${API}reenviar`, { viagem: v.name, parada: p.parada });
    await depois();
  });
  if (!c && naoEnvia) return null;
  return (
    <View style={{ gap: 12 }}>
      <Text style={e.apoio}>
        {!c
          ? 'Envie o XML da NF-e: o app manda ao e-mail do destinatário, que está nele, um link para confirmar a entrega. Sem isso, a entrega se prova com a foto do canhoto.'
          : !c.tem_email
            ? `O XML da NF-e não tem o e-mail de ${c.razao_social}. A entrega se prova com a foto do canhoto.`
            : c.enviado_em
              ? `Link enviado a ${c.razao_social}${c.email ? `, em ${c.email},` : ''} em ${quando(c.enviado_em)}. Se ninguém confirmar no app, vale a foto do canhoto.`
              : `O link para ${c.razao_social}${c.email ? `, em ${c.email},` : ''} sai quando o caminhão sair para a entrega.`}
      </Text>
      {!!c?.pode_reenviar && <Botao secundario e={botoes} texto="Enviar o link de novo" ocupado={ocupado} acao={reenviar} />}
      {!naoEnvia && <Botao secundario e={botoes} texto={c ? 'Trocar o XML da NF-e' : 'Enviar o XML da NF-e'} ocupado={ocupado} acao={enviar} />}
      <Aviso texto={erro} />
    </View>
  );
}
