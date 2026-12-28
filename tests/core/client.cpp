// Line-driven host for the real client core. Each command starts with an instance number.
#include <psa/crypto.h>
#include <psa/crypto_extra.h>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <vector>
#include "sesame_core.h"

using namespace libsesame3bt;
using namespace libsesame3bt::core;

struct Instance : SesameBLEBackend {
  explicit Instance(int id) : id(id), client(*this) {
    client.set_state_callback([id](auto &, state_t s) { std::cout << id << " state " << int(s) << '\n'; });
    client.set_status_callback([id](auto &, const Status &s) {
      std::cout << id << " status " << s.in_lock() << s.in_unlock() << s.battery_critical() << ' ' << s.voltage() << ' '
                << s.battery_pct() << ' ' << s.position() << '\n';
    });
  }
  bool write_to_tx(const uint8_t *data, size_t size) override {
    std::cout << id << " tx " << util::bin2hex(data, size) << '\n';
    return !fail;
  }
  int id;
  bool fail = false;
  SesameClientCore client;
};

int main() {
  std::map<int, std::unique_ptr<Instance>> instances;
  std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream in(line);
    int id;
    std::string command, arg;
    in >> id >> command >> std::ws;
    std::getline(in, arg);
    auto &slot = instances[id];
    if (!slot)
      slot = std::make_unique<Instance>(id);
    auto &client = slot->client;
    result_t rc = result_t::success;
    if (command == "begin") {
      rc = client.begin(static_cast<Sesame::model_t>(std::stoi(arg)));
    } else if (command == "key") {
      rc = client.set_keys("", arg);
    } else if (command == "rx") {
      std::vector<std::byte> data(arg.size() / 2);
      size_t size;
      util::hex2bin(arg, data.data(), data.size(), size);
      rc = client.on_received(data.data(), size);
    } else if (command == "lock") {
      rc = client.lock(arg);
    } else if (command == "unlock") {
      rc = client.unlock(arg);
    } else if (command == "disconnect") {
      client.on_disconnected();
    } else if (command == "fail") {
      slot->fail = arg == "1";
    } else if (command == "destroy") {
      slot.reset();
    } else if (command == "slots") {
      mbedtls_psa_stats_t stats;
      mbedtls_psa_get_stats(&stats);
      std::cout << id << " slots " << stats.MBEDTLS_PRIVATE(volatile_slots) << '\n';
    }
    std::cout << "rc " << int(rc) << std::endl;
  }
}
