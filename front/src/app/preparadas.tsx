// Notas preparadas da Empresa (#88): as que ela mandou a quem contrata, com a situação e a devolução.
// Cada uma abre em /preparada; o PDF e o XML de cada frete saem na tela Notas, que lista só as Notas dela.
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { chamar } from '../api';
import { Aviso, BotaoLink, documento, e, LinhaNota, LinkTexto, Lista, Placa, Tela, Texto, Titulo, type ResumoDaNota } from '../pecas';
import { porque } from '../mensagem';

type Item = ResumoDaNota & { preparo: string; preparo_motivo?: string; tac_documento: string };

export default function NotasPreparadas() {
  const [itens, setItens] = useState<Item[] | null>(null);
  const [erro, setErro] = useState('');

  useEffect(() => {
    chamar('rota.emissor.preparada.listar').then(setItens, (e) => setErro(porque(e)));
  }, []);

  return (
    <Tela>
      <View style={e.entre}>
        <Titulo>Notas preparadas</Titulo>
        <BotaoLink href={{ pathname: '/nota', params: { preparar: '1' } }} texto="Nova Nota preparada" />
      </View>
      <Texto>Preencha o frete, o CIOT e o seguro. O TAC recebe um link, confere e emite; ele muda só o veículo, o percurso e a conta ou o PIX em que recebe, e você recebe um aviso se ele trocar a conta.</Texto>
      <Aviso texto={erro} />
      <Placa titulo="Enviadas" ao_lado={<LinkTexto href="/notas" texto="PDF e XML dos fretes emitidos" />}>
        {itens === null && !erro ? <Texto apoio>Abrindo as Notas preparadas...</Texto> : null}
        {itens?.length === 0 ? <Texto apoio>Nenhuma Nota preparada ainda.</Texto> : null}
        <Lista>
          {(itens ?? []).map((n) => (
            <View key={n.name} style={e.pilha}>
              {/* Na linha, quem emite (o TAC) e o passo do preparo ficam no lugar do remetente. */}
              <LinhaNota nota={{ ...n, remetente: `TAC ${documento(n.tac_documento)}, ${n.preparo.toLowerCase()}` }} />
              {n.preparo_motivo ? <Texto apoio>{`Devolvida: ${n.preparo_motivo}`}</Texto> : null}
            </View>
          ))}
        </Lista>
      </Placa>
    </Tela>
  );
}
