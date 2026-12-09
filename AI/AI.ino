#include <Wire.h>

#define SDA_PIN 5
#define SCL_PIN 6

#define MPU6050_ADDR 0x68

// Sortie CSV lue par le script Python data_acquisition :
// ax,ay,az,gx,gy,gz,temp
// (g, g, g, deg/s, deg/s, deg/s, degC)

// Pleines echelles par defaut du MPU6050
#define ACCEL_LSB_PER_G 16384.0
#define GYRO_LSB_PER_DPS 131.0

static void writeRegister(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(reg);
  Wire.write(value);
  Wire.endTransmission();
}

void setup() {
  Serial.begin(115200);
  delay(1000);

  // Initialisation I2C
  Wire.begin(SDA_PIN, SCL_PIN);

  // Reveil du MPU6050 (sortie du mode sleep)
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x6B);
  Wire.write(0x00);
  if (Wire.endTransmission() != 0) {
    Serial.println("# ERROR: MPU6050 not detected. Check wiring!");
    while (1) {
      delay(1000);
    }
  }

  // Filtre passe-bas ~44 Hz et frequence d'echantillonnage ~100 Hz
  writeRegister(0x1A, 0x03);
  writeRegister(0x19, 0x09);

  // Plages +-2 g et +-250 deg/s (valeurs par defaut, explicite)
  writeRegister(0x1C, 0x00);
  writeRegister(0x1B, 0x00);

  Serial.println("# MPU6050 ready (100 Hz)");
  Serial.println("ax,ay,az,gx,gy,gz,temp");
}

void loop() {
  int16_t AcX, AcY, AcZ;
  int16_t GyX, GyY, GyZ;
  int16_t Temp;

  // Lecture des 14 registres a partir de 0x3B
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x3B);
  Wire.endTransmission(false);

  Wire.requestFrom(MPU6050_ADDR, 14, true);
  if (Wire.available() < 14) {
    delay(10);
    return;
  }

  // Lecture des octets haut puis bas (sans dépendre de l'ordre d'évaluation)
  uint8_t raw[14];
  for (uint8_t i = 0; i < 14; i++) {
    raw[i] = Wire.read();
  }

  AcX = (int16_t)((raw[0] << 8) | raw[1]);
  AcY = (int16_t)((raw[2] << 8) | raw[3]);
  AcZ = (int16_t)((raw[4] << 8) | raw[5]);

  Temp = (int16_t)((raw[6] << 8) | raw[7]);

  GyX = (int16_t)((raw[8] << 8) | raw[9]);
  GyY = (int16_t)((raw[10] << 8) | raw[11]);
  GyZ = (int16_t)((raw[12] << 8) | raw[13]);

  float ax = AcX / ACCEL_LSB_PER_G;
  float ay = AcY / ACCEL_LSB_PER_G;
  float az = AcZ / ACCEL_LSB_PER_G;
  float gx = GyX / GYRO_LSB_PER_DPS;
  float gy = GyY / GYRO_LSB_PER_DPS;
  float gz = GyZ / GYRO_LSB_PER_DPS;
  float temperature = Temp / 340.0 + 36.53;

  // Une ligne CSV par echantillon
  Serial.print(ax, 4);   Serial.print(',');
  Serial.print(ay, 4);   Serial.print(',');
  Serial.print(az, 4);   Serial.print(',');
  Serial.print(gx, 3);   Serial.print(',');
  Serial.print(gy, 3);   Serial.print(',');
  Serial.print(gz, 3);   Serial.print(',');
  Serial.println(temperature, 2);

  delay(10);
}
