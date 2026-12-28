// Unmodified upstream SesameServerCore on mbedTLS 3.6, acting as the lock.
#include <iostream>
#include <sstream>
#include <vector>
#include "libsesame3bt/ServerCore.h"
#include "libsesame3bt/util.h"

using namespace libsesame3bt;
using namespace libsesame3bt::core;

struct Backend : ServerBLEBackend {
  bool write_to_central(uint16_t, const uint8_t *data, size_t size) override {
    std::cout << "tx " << util::bin2hex(data, size) << '\n';
    return true;
  }
};

int main() {
  Backend backend;
  SesameServerCore server(backend, 1);
  const uint8_t uuid[16]{};
  Sesame::mecha_status_5_t status{};
  status.battery = 2925;
  status.position = -42;
  status.in_lock = true;
  server.set_mecha_status(status);
  server.set_auto_send_flags(auto_send::flags::mecha_status);
  server.set_on_login_callback([](uint16_t) { std::cout << "login\n"; });
  server.set_on_command_callback([](uint16_t, Sesame::item_code_t code, const std::string &tag, auto, float, float, auto) {
    std::cout << "command " << int(code) << ' ' << tag << '\n';
    return Sesame::result_code_t::success;
  });
  result_t rc = server.begin(Sesame::model_t::sesame_5_us, uuid);
  std::cout << "rc " << int(rc) << std::endl;
  std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream in(line);
    std::string command, arg;
    in >> command >> arg;
    rc = result_t::success;
    if (command == "key") {
      std::array<std::byte, 16> key;
      util::hex2bin(arg, key);
      server.set_registered(key);
    } else if (command == "subscribe") {
      rc = server.on_subscribed(1);
    } else if (command == "disconnect") {
      server.on_disconnected(1);
    } else if (command == "status") {
      status.in_lock = arg == "1";
      rc = server.send_notify(1, Sesame::op_code_t::publish, Sesame::item_code_t::mech_status,
                              reinterpret_cast<const std::byte *>(&status), sizeof(status));
    } else if (command == "rx") {
      std::vector<std::byte> data(arg.size() / 2);
      size_t size;
      util::hex2bin(arg, data.data(), data.size(), size);
      rc = server.on_received(1, data.data(), size);
    }
    std::cout << "rc " << int(rc) << std::endl;
  }
}
