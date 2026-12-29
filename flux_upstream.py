"""Authoritative official HF revision metadata, no weights included or downloaded.
Source: https://huggingface.co/api/models/OpenVINO/FLUX.2-klein-4B-int4-ov/revision/bbe14e71af1b35e23613fc50cefe669ba90bdb81?blobs=true
Verified exact revision and 28 sibling files via independent CTO official metadata query.
"""
MODEL_ID='OpenVINO/FLUX.2-klein-4B-int4-ov'
REVISION='bbe14e71af1b35e23613fc50cefe669ba90bdb81'
# filename, bytes, hash scheme, trusted digest
ROWS=[
('.gitattributes',1580,'git','f1ca65ce6a5b0774360fde1ec05157d9f937aaa2'),
('README.md',5083,'git','4380f2fa1230fbee91aa4f44782299b2739cd52a'),
('model_index.json',495,'git','d4a45d0b894daf025b3fdfd53df7c6ac7f0dd954'),
('openvino_config.json',436,'git','7c3ed566a5215a2cd9ee108ed6a5193e2d81533b'),
('scheduler/scheduler_config.json',481,'git','92a54da02a3c74a1398f86311d4453abed11b249'),
('text_encoder/config.json',1535,'git','8b3a6370cf7d473a5c9975714ba9c870ac6bdace'),
('text_encoder/openvino_model.bin',2289780984,'sha256','56180469e9a0995dae805d33a1a91dc2f5163d83f36d2a1f68dc579136cb0450'),
('text_encoder/openvino_model.xml',3455347,'git','dc22bd4645fb686df0cff3a39cca556ce96df010'),
('tokenizer/added_tokens.json',707,'git','b54f9135e44c1e81047e8d05cb027af8bc039eed'),
('tokenizer/chat_template.jinja',4168,'git','01be9b307daa2d425f7c168c9fb145a286e0afb4'),
('tokenizer/merges.txt',1671853,'git','31349551d90c7606f325fe0f11bbb8bd5fa0d7c7'),
('tokenizer/openvino_detokenizer.bin',2189720,'sha256','ad8a8f099bf691563767350f8a261f80345cf06ebc4b64143afb80c5fc08cb8d'),
('tokenizer/openvino_detokenizer.xml',11767,'git','a144d84e4355ad9f8d2760512ec6563584576d84'),
('tokenizer/openvino_tokenizer.bin',5588856,'sha256','978e86f02856bfd6583bb9323c306037a98cfa7f2b91250ee6ac294b4faacdcc'),
('tokenizer/openvino_tokenizer.xml',30357,'git','6e5452d28876fa2139645b51b4378f84c2ce5bae'),
('tokenizer/special_tokens_map.json',613,'git','ac23c0aaa2434523c494330aeb79c58395378103'),
('tokenizer/tokenizer.json',11422654,'sha256','aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4'),
('tokenizer/tokenizer_config.json',5404,'git','ddaf69808214a44fdd26d3785b66c1367c78277a'),
('tokenizer/vocab.json',2776833,'git','4783fe10ac3adce15ac8f358ef5462739852c569'),
('transformer/config.json',516,'git','f55c6d5a8e6a6159eca28432560c04a5ebcc2cf7'),
('transformer/openvino_model.bin',2013683656,'sha256','78fe92d671612780d36b0e1c9a53c65fabf8b98207b1d38cf862630a33f9e3c9'),
('transformer/openvino_model.xml',2113450,'git','c5e994b3660e0aed6dca6fa4f99bcef1e7e0cc0e'),
('vae_decoder/config.json',5219,'git','d99ccd76cd039326a8c92e54e12b53ea55dcce99'),
('vae_decoder/openvino_model.bin',49391544,'sha256','19a4ea4a16ab210c40bbd57cc1902504d63d0cae64f56096cc8aa3661fb12c3c'),
('vae_decoder/openvino_model.xml',330786,'git','e45e6982dd117ea95759960dc6bb6e4d457d1897'),
('vae_encoder/config.json',819,'git','645a6296c151061229e5060a6b1b4010b6357022'),
('vae_encoder/openvino_model.bin',34159280,'sha256','9b9e6fa4212e9b53688e548923ca53e16dce5d3c71797306552d91bb7376b238'),
('vae_encoder/openvino_model.xml',259953,'git','1790cca353221ec69941915bbe84ef6b3c6dff2f')]
EXPECTED={name:{'size':size,'scheme':scheme,'digest':digest} for name,size,scheme,digest in ROWS}
assert len(EXPECTED)==28 and sum(x['size'] for x in EXPECTED.values())==4416894096
