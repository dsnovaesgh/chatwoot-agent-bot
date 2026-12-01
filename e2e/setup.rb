# rails runner: builds the clinic's workspace and prints the ids and tokens the test needs.
account = Account.create!(name: 'Clinica Sorriso Pleno (demo)')

user = User.new(name: 'Bia (recepcao)', email: 'bia@example.com',
                password: 'E2e-Password-1!', password_confirmation: 'E2e-Password-1!')
user.skip_confirmation!
user.save!
AccountUser.create!(account: account, user: user, role: :administrator)

channel = Channel::Api.create!(account: account)
inbox = Inbox.create!(account: account, channel: channel, name: 'WhatsApp (simulado)')
InboxMember.create!(inbox: inbox, user: user)

team = Team.create!(account: account, name: 'recepcao')
%w[novo qualificado humano urgente perdido perdido_convenio].each do |title|
  Label.create!(account: account, title: title)
end

bot = AgentBot.create!(name: 'Assistente', account: account, outgoing_url: ENV.fetch('BOT_URL'))
AgentBotInbox.create!(inbox: inbox, agent_bot: bot, account: account)

puts JSON.generate(
  account_id: account.id,
  inbox_identifier: channel.identifier,
  bot_token: bot.access_token.token,
  bot_secret: bot.secret,
  user_token: user.access_token.token,
  team_id: team.id
)
